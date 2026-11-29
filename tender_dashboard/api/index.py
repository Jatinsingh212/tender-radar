"""Vercel Serverless Function entry point for Tender Radar."""
import os
import sys

# Ensure parent directory is in python sys.path
PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PARENT not in sys.path:
    sys.path.insert(0, PARENT)

from app import app
