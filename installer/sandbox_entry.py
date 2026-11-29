"""Entry point of the packaged sandbox interpreter (standard library only)."""
import sys

from titan.security.sandbox_runner import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
