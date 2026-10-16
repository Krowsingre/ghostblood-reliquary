import os

os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.ffmpeg.info=false")

from ghostblood.app import run


if __name__ == "__main__":
    raise SystemExit(run())
