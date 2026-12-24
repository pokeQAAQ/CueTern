"""Keep optional speech fixtures outside source control."""
from pathlib import Path
from unittest import skipUnless


def uses_audio(*stems):
    here=Path(__file__).resolve().parent/"qa"
    return skipUnless(all((here/(name+".wav")).is_file() for name in stems),
                      "Optional local audio fixtures: "+", ".join(stems))
