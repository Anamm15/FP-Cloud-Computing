// Monochrome academic components matching proposal-TA-typst-formatter.

#let muted = rgb("#4A4A4A")
#let header-gray = rgb("#D9D9D9")

/// Inline placeholder marker (monochrome italic).
#let fill(body) = text(style: "italic", fill: muted)[\[FILL: #body\]]

/// Table header cell label.
#let th(label) = text(weight: "bold")[#label]

/// Clean black-and-white table with 0.5pt borders and #D9D9D9 header row.
#let styled-table(columns: auto, size: 9.5pt, ..args) = {
  set text(size: size)
  set par(justify: false, first-line-indent: 0pt, leading: 0.55em)
  table(
    columns: columns,
    align: left,
    stroke: 0.5pt + black,
    inset: 5pt,
    fill: (_, row) => if row == 0 { header-gray } else { none },
    ..args,
  )
}

/// Compact report header block on Page 1 (keeps main report <= 15 pages).
#let report-header(data) = {
  align(center)[
    #text(size: 14pt, weight: "bold")[#upper(data.title)] \
    #v(0.2em)
    #text(size: 11pt)[
      #data.subtitle - #data.institution.department, #data.institution.university (#data.year)
    ]
  ]
  v(0.4em)
  styled-table(
    columns: (1.1fr, 0.9fr, 1.3fr, 1.5fr, 1.1fr),
    size: 8.5pt,
    table.header(th[Student], th[NRP], th[Part 1 Role], th[Part 2 Role], th[Host]),
    ..data.members.map(m => (
      m.name,
      m.nrp,
      m.part1,
      m.part2,
      raw(m.host),
    )).flatten(),
  )
  v(0.3em)
  line(length: 100%, stroke: 0.8pt + black)
}

/// Monochrome note/rule callout box.
#let callout(title, body) = block(
  width: 100%,
  fill: luma(248),
  stroke: 0.5pt + black,
  inset: (x: 10pt, y: 8pt),
  breakable: false,
)[
  #text(weight: "bold", size: 10.5pt)[#title]
  #block(above: 4pt, below: 0pt)[
    #set text(size: 10.5pt)
    #body
  ]
]

/// Source code figure wrapper (matches kode-sumber).
#let kode-sumber(caption: "", body) = figure(
  kind: "kode",
  supplement: [Listing],
  caption: caption,
  block(
    fill: luma(248),
    stroke: 0.5pt + luma(200),
    radius: 3pt,
    inset: (x: 12pt, y: 10pt),
    width: 100%,
    align(left, body),
  ),
)

/// Dashed placeholder frame for charts/graphs (color permitted inside chart images).
#let evidence-box(height: 4.5cm, label) = block(
  width: 100%,
  height: height,
  fill: luma(250),
  stroke: (paint: black, thickness: 0.6pt, dash: "dashed"),
  inset: 12pt,
)[
  #align(center + horizon)[#fill(label)]
]

/// Standard one-page layout for each student in Section 9.
#let member-section(
  name: "",
  role-summary: "",
  built: [],
  wrong: [],
  learned: [],
) = {
  heading(level: 2)[#name - #role-summary]
  [*What I Built*]
  block(above: 4pt, below: 10pt)[#built]
  [*What Went Wrong*]
  block(above: 4pt, below: 10pt)[#wrong]
  [*What I Learned*]
  block(above: 4pt, below: 10pt)[#learned]
}
