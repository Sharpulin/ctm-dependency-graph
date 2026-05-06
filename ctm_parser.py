"""
ctm_parser.py  (root shim — backward compatibility)
====================================================
Re-exporta todo desde src.parser.ctm_parser para que scripts heredados
que hagan "from ctm_parser import ..." o "python ctm_parser.py ..." sigan funcionando.

El modulo canonico es src/parser/ctm_parser.py.
"""
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from src.parser.models import (        # noqa: F401
    CTYPE_A_TO_B,
    CTYPE_ENDED,
    CTYPE_EXTERNAL,
    CTYPE_JOBNAME,
    DependencyEdge,
    JobNode,
    ParseStats,
)
from src.parser.ctm_parser import (    # noqa: F401
    CtmGraphParser,
    _classify,
    _job_id,
    parse_directory,
    _main,
)

if __name__ == "__main__":
    sys.exit(_main(sys.argv))
