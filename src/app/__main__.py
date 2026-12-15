"""python -m src.app [--port 8790] [--workspace workspace]"""
import sys

from src.app.server import main

sys.exit(main())
