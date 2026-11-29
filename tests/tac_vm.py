"""The three-address-code interpreter lives in compiler/tacvm.py; the tests import it from here."""
from compiler.tacvm import NUM, Ref, VMError, run  # noqa: F401