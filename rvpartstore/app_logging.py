"""Reusable logging setup for scheduled jobs.

Call setup_logging("<project_name>") once at startup. It writes to
D:\\log_folder\\<project_name>.log (rotated weekly, Monday 00:00); rotated
backups go to D:\\log_folder\\backup\\ (52 kept). Still prints to the console
when run manually, and captures existing print()/errors into the log.
"""

import logging
import logging.handlers
import os
import sys
import threading
import time

# All projects log into this shared folder; the file name is the project name.
# Rotated backups are moved into the "backup" subfolder.
LOG_DIR = r"D:\log_folder"


class _StreamToLogger:
    """File-like object that forwards writes to a logger."""

    _local = threading.local()

    def __init__(self, logger, level):
        self._logger = logger
        self._level = level
        self._buffer = ""

    def write(self, message):
        if getattr(self._local, "writing", False):
            try:
                sys.__stderr__.write(message)
                sys.__stderr__.flush()
            except Exception:
                pass
            return len(message)

        self._local.writing = True

        try:
            self._buffer += message

            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)

                if line.strip():
                    self._logger.log(self._level, line)

        finally:
            self._local.writing = False

        return len(message)

    def flush(self):
        if getattr(self._local, "writing", False):
            return

        self._local.writing = True

        try:
            if self._buffer.strip():
                self._logger.log(
                    self._level,
                    self._buffer.strip()
                )

            self._buffer = ""

        finally:
            self._local.writing = False

    def isatty(self):
        return False

class ProjectNameFilter(logging.Filter):
    def __init__(self, project_name):
        super().__init__()
        self.project_name = project_name

    def filter(self, record):
        record.project_name = self.project_name
        return True

class _BackupDirTimedRotatingFileHandler(logging.handlers.TimedRotatingFileHandler):
    """Like TimedRotatingFileHandler, but keeps rotated backups in a ``backup``
    subfolder instead of leaving them next to the active log. Both the naming
    (on rotation) and the ``backupCount`` cleanup are redirected there — the base
    class only ever looks in the active log's dir."""

    def __init__(self, filename, backup_dir, **kwargs):
        self._backup_dir = backup_dir
        os.makedirs(backup_dir, exist_ok=True)
        super().__init__(filename, **kwargs)

    def rotate(self, source, dest):
        for attempt in range(5):
            try:
                return super().rotate(source, dest)
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(1)

    def rotation_filename(self, default_name):
        # Keep the file name, just move it into the backup subfolder.
        return os.path.join(self._backup_dir, os.path.basename(default_name))

    def getFilesToDelete(self):
        prefix = os.path.basename(self.baseFilename) + "."
        result = []
        for name in os.listdir(self._backup_dir):
            if name.startswith(prefix):
                suffix = name[len(prefix):]
                if self.extMatch.match(suffix):
                    result.append(os.path.join(self._backup_dir, name))
        if self.backupCount <= 0 or len(result) <= self.backupCount:
            return []
        result.sort()
        return result[:len(result) - self.backupCount]


def setup_logging(project_name, log_dir=LOG_DIR, level=logging.INFO, capture_print=True):
    os.makedirs(log_dir+r"\errors", exist_ok=True)

    root = logging.getLogger()
    root.setLevel(level)
    for handler in root.handlers:
        root.removeHandler(handler)
        handler.close()

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    # Weekly rotation (Monday 00:00); rotated files moved to <log_dir>\backup.
    file_handler = _BackupDirTimedRotatingFileHandler(
        os.path.join(log_dir, project_name + ".log"),
        backup_dir=os.path.join(log_dir, "backup"),
        when="W0",
        backupCount=52,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    # Error log
    error_handler = _BackupDirTimedRotatingFileHandler(
        os.path.join(log_dir + r"\errors", project_name+"_error.log"),
        backup_dir=os.path.join(log_dir, "backup"),
        when="W0",  # Every Monday
        backupCount=52,  # Keep 52 weeks of backups
        encoding="utf-8",
    )
    fmt_error = logging.Formatter(
        "%(asctime)s [%(filename)s:%(lineno)d] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    project_filter = ProjectNameFilter(project_name)

    error_handler.setLevel(logging.ERROR)
    error_handler.setFormatter(fmt_error)
    error_handler.addFilter(project_filter)
    root.addHandler(error_handler)

    original_stdout = sys.__stdout__
    if original_stdout is not None:
        console_handler = logging.StreamHandler(original_stdout)
        console_handler.setFormatter(fmt)
        root.addHandler(console_handler)

    if capture_print:
        sys.stdout = _StreamToLogger(logging.getLogger("stdout"), logging.INFO)
        sys.stderr = _StreamToLogger(logging.getLogger("stderr"), logging.ERROR)

    return root