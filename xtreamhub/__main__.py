import argparse
import logging
import logging.config
import signal
import sys
import threading

from .app import Application
from .config import ConfigError, load_config

_LOGGER = logging.getLogger(__name__)


def main() -> int:
    arg_parser = argparse.ArgumentParser(prog="xtreamhub",
                                         description='iptv proxy and media provider (Organize, Aggregate, Transcode and Serve it over XTreamCode API)')
    arg_parser.add_argument('-config', help='YAML config file', required=True)
    arg_parser.add_argument('-dump', help='Dump media list found', action='store_true')
    args = arg_parser.parse_args()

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
    signal.signal(signal.SIGINT, lambda signum, frame: stop_requested.set())
    signal.signal(signal.SIGTERM, lambda signum, frame: stop_requested.set())

    application.start()
    _LOGGER.info('XTreamCode server is running ... (Ctrl+C or SIGTERM to quit)')
    _LOGGER.info('URL: ' + application.get_url())

    # A timeout keeps the main thread responsive to signals on Windows
    while not stop_requested.wait(0.5):
        pass

    _LOGGER.info('Stopping ...')
    application.stop()
    application.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
