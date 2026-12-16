// Unnumbered level-1 heading for front matter and appendix (matches headz.typ).

#let headz(outlined: true, size: auto, body) = heading(
  level: 1,
  outlined: outlined,
  numbering: none,
  if size != auto { text(size: size, body) } else { body },
)
