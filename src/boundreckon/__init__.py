"""boundreckon — an enforcement harness for coding agents.

Instruction packs and written conventions ask an agent to stay inside a
task's boundaries and to finish only when the work is done. boundreckon
checks instead: it locks a run to the files its task spec declares,
refuses out-of-scope changes with a specific reason, and blocks a
completion claim until every declared acceptance check passes.
"""

__version__ = "0.1.0"
