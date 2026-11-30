"""Run the Milestone 1 engine on the XPO Base and Downside models and print the results.

    python run_xpo.py            # summary tables
    python run_xpo.py --explain  # also print a few "open to see how" boxes
"""

import sys
from pathlib import Path

from engine.analysis import Options, analyze
from engine.report import to_text
from engine.terms import load_capital_structure, load_recovery_assumptions, load_terms

HERE = Path(__file__).parent
MODELS = [HERE / "XPO_CREDIT_Underwriting_Model Base.xlsx",
          HERE / "XPO_CREDIT_Underwriting_Model Downside.xlsx"]

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    result = analyze(
        MODELS,
        load_terms(HERE / "fixtures" / "xpo_terms.json"),
        load_capital_structure(HERE / "fixtures" / "xpo_capital_structure.json"),
        load_recovery_assumptions(HERE / "fixtures" / "xpo_sp_recovery.json"),
        Options(),
    )
    print(to_text(result, show_explanations="--explain" in sys.argv))
