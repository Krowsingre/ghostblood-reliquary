"""Public key for Update on Startup.

Empty in the source tree: a build made from source never updates itself.
The release workflow writes the real key here, derived from the
GHOSTBLOOD_UPDATE_SIGNING_KEY secret, just before PyInstaller runs.
"""

UPDATE_PUBLIC_KEY = ""
