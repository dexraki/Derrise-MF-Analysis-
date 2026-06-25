# PythonAnywhere WSGI entry point
# In PythonAnywhere dashboard, set:
#   Source code: /home/<username>/plan-with-robin
#   Working directory: /home/<username>/plan-with-robin
#   WSGI file: this file
#   Python version: 3.11+

import sys
import os

# Add project root to path
project_home = os.path.dirname(os.path.abspath(__file__))
if project_home not in sys.path:
    sys.path.insert(0, project_home)

from app import create_app
application = create_app()
