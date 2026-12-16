// Page setup, typography, header/footer, and spacing rules
// matching proposal-TA-typst-formatter, adapted to the 15-page Phase 9 Report.

#let template(body) = {
  // Page setup: exact margins, no top header, odd-right / even-left page number footer
  set page(
    paper: "a4",
    margin: (left: 3cm, right: 2cm, top: 3cm, bottom: 2.5cm),
    header: none,
    numbering: "1",
    footer: context {
      let fmt = here().page-numbering()
      if fmt != none {
        let pnum = counter(page).display(fmt)
        if calc.odd(here().page()) { align(right, pnum) }
        else { align(left, pnum) }
      }
    },
  )

  // Typography: 12pt serif (Liberation Serif is metric-compatible with Times New Roman)
  set text(
    font: "Liberation Serif",
    size: 12pt,
    fill: black,
    lang: "en",
    hyphenate: false,
  )

  // Paragraph spacing & justification
  set par(
    justify: true,
    leading: 0.65em,
    spacing: 1.5em,
    linebreaks: "optimized",
  )

  // List & enum indentation
  set enum(indent: 0.8cm, body-indent: 0.6em)
  set list(indent: 1.25cm, body-indent: 0.6em)

  // Figure & table numbering: 1.1 per section, 9pt italic caption, table caption on top
  set figure(
    numbering: (..n) => {
      let h = counter(heading).get()
      let ch = if h.len() > 0 { h.at(0) } else { 0 }
      numbering("1.1", ch, n.pos().at(0))
    },
    gap: 0.65em,
  )
  show figure.caption: set text(size: 9pt, style: "italic")
  show figure.where(kind: table): set figure.caption(position: top)

  // Default table rules
  show table: set text(size: 10pt)
  show table: set par(justify: false, first-line-indent: 0pt)
  set table(stroke: 0.5pt + black, inset: 5.5pt)

  // Inline code
  show raw.where(block: false): set text(font: "Liberation Mono", size: 9.5pt)

  // Heading numbering: 1. / 1.1 / 1.1.1 (compact flow to fit <= 15 pages)
  set heading(numbering: "1.1.")

  show heading.where(level: 1): it => {
    counter(figure.where(kind: image)).update(0)
    counter(figure.where(kind: table)).update(0)
    counter(figure.where(kind: "kode")).update(0)

    block(above: 1.5em, below: 0.7em, sticky: true,
      text(size: 14pt, weight: "bold")[
        #if it.numbering != none [
          #counter(heading).display("1.") #h(0.4em)
        ]
        #it.body
      ]
    )
  }

  show heading.where(level: 2): it => {
    block(above: 1.2em, below: 0.6em, sticky: true,
      text(size: 13pt, weight: "bold")[
        #counter(heading).display("1.1") #h(0.4em) #it.body
      ]
    )
  }

  show heading.where(level: 3): it => {
    block(above: 1.2em, below: 0.6em, sticky: true,
      text(size: 12pt, weight: "bold")[
        #counter(heading).display("1.1.1") #h(0.4em) #it.body
      ]
    )
  }

  body
}
