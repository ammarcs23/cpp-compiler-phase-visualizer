"""Compiler core: pure-Python, GUI-independent implementation of each phase."""
from .pipeline import PHASES, CompilationResult, compile_source

__all__ = ["PHASES", "CompilationResult", "compile_source"]
