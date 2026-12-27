"""Sending sessions to a store and getting them back.

The only package that may use a network. Only ``push``, ``pull`` and ``init`` import it, inside
their command functions, so that every other command cannot send anything (tested).
"""
