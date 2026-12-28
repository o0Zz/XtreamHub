import argparse
import getpass
import logging
import logging.config
import os
import signal
import sys
import threading

from .app import Application
from .config import ConfigError, load_config
from .utils.passwordhash import hash_password

_LOGGER = logging.getLogger(__name__)


def print_password_hash() -> int:
    password = getpass.getpass("Password of the web administrator: ")
    if len(password) < 8:
        print("At least 8 characters", file=sys.stderr)
        return 1
    if getpass.getpass("Again: ") != password:
        print("The passwords differ", file=sys.stderr)
        return 1
    print(hash_password(password))
    return 0


def main() -> int:
    arg_parser = argparse.ArgumentParser(prog="xtreamhub",
                                         description='IPTV hub: aggregates, organizes and serves media over the Xtream Codes API')
    arg_parser.add_argument('-config', help='YAML config file')
    arg_parser.add_argument('-dump', help='Dump media list found', action='store_true')
    arg_parser.add_argument('-hash-password', help='Ask a password and print the password_hash of an admin user', action='store_true')
    args = arg_parser.parse_args()

    if args.hash_password:
        return print_password_hash()
    if not args.config:
        arg_parser.error("the following arguments are required: -config")

    try:
        config = load_config(args.config)
    except ConfigError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        return 1

    if config.logger:
        logging.config.dictConfig(config.logger)
    else:
        logging.basicConfig(level=logging.INFO)

    try:
        application = Application(config)
    except ConfigError as e:
        _LOGGER.error(f"Configuration error: {e}")
        return 1

    if args.dump:
        application.dump()
        application.close()
        return 0

    stop_requested = threading.Event()
    restart_requested = threading.Event()
    signal.signal(signal.SIGINT, lambda signum, frame: stop_requested.set())
    signal.signal(signal.SIGTERM, lambda signum, frame: stop_requested.set())

    def restart():
        restart_requested.set()
        stop_requested.set()

    admin = None
    if config.admin is not None:
        from .admin.server import AdminServer
        try:
            admin = AdminServer(application, config.admin, args.config, restart)
        except OSError as e:
            _LOGGER.error(f"The web administration cannot listen on {config.admin.bind_addr}:{config.admin.bind_port} ({e})")
            application.close()
            return 1

    try:
        application.start()
    except OSError as e:
        _LOGGER.error(f"The server cannot listen on {config.server.bind_addr}:{config.server.bind_port} ({e})")
        application.close()
        return 1
    if admin is not None:
        admin.start()
    _LOGGER.info('XTreamCode server is running ... (Ctrl+C or SIGTERM to quit)')
    _LOGGER.info('URL: ' + application.get_url())

    # A timeout keeps the main thread responsive to signals on Windows
    while not stop_requested.wait(0.5):
        pass

    _LOGGER.info('Stopping ...')
    if admin is not None:
        admin.stop()
    application.stop()
    application.close()

    if restart_requested.is_set():
        _LOGGER.info('Restarting ...')
        logging.shutdown()
        # Same process id: works the same in a container, as a service or in a terminal
        os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])
    return 0


if __name__ == "__main__":
    sys.exit(main())
