# Final talk (17.12.2026, 12:00-13:00, OAT V 10.6)

`main.tex` includes one file per part in `sections/`; edit only your own file (owner in the first
line), put figures in `figures/`. Remove every `\todo{...}` before the talk.

Build (needs Docker, no local TeX install):

    docker run --rm -v "$PWD":/w -w /w texlive/texlive:latest-small latexmk -pdf main.tex
