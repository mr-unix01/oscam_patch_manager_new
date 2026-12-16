"""Aiuti per chiamare Git in modo prevedibile, indipendente dalla configurazione dell'utente."""

# I diff passati a git apply non devono ereditare le preferenze di visualizzazione
# (diff.noprefix, diff.external, color.ui, diff.renames, diff.algorithm, ...).
PATCH_DIFF = ("diff", "--binary", "--full-index", "--no-color", "--no-ext-diff",
              "--no-textconv", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/",
              "--unified=3", "--diff-algorithm=myers", "--submodule=short",
              "--ignore-submodules=none")
