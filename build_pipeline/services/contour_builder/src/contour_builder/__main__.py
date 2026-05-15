from __future__ import annotations

import logging
import sys

from contour_builder.config import load_config
from contour_builder.errors import ConfigError, PipelineError
from contour_builder.pipeline import run_pipeline


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        main_config, input_config = load_config()
        run_pipeline(main_config, input_config)
    except (ConfigError, PipelineError) as exc:
        logging.error("%s", exc)
        return 1
    except Exception:
        logging.exception("Unhandled contour builder failure")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
