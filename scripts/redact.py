"""Mask common credential formats before displaying or sending transcript text."""
import re

SECRET = re.compile(r'(?i)\b(?:bearer\s+|(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret)["\']?\s*[:=]\s*["\']?|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-))[\w./+=:-]+')
