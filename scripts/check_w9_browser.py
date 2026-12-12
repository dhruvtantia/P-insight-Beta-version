"""Run W9 account browser journeys through the isolated synthetic harness."""
import sys
from check_w8_browser import main

if __name__ == '__main__':
    sys.exit(main(stage='w9'))
