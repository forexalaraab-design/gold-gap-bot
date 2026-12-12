# -*- coding: utf-8 -*-
"""يجعل جذر المستودع على مسار الاستيراد كي تُستورد حزمتَي `multi_bot` و`tools`."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
