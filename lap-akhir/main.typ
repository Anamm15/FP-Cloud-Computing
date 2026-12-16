// ============================================================
// Phase 9 Final Report - Main Entrypoint
// Structure: At most 15 pages (Sections 1-9) + Appendix (Team Log)
// ============================================================

#import "template/lib.typ": *
#import "template/template.typ": template

#let data = yaml("data.yaml")

#set document(
  title: data.title,
  author: data.members.map(m => m.name),
)

#show: template

// Compact title & team roster header at top of Page 1
#report-header(data)

// Sections 1-8 (shared team sections)
#include "content/chapters/01-architecture.typ"
#include "content/chapters/02-nist-matrix.typ"
#include "content/chapters/03-catalog-pricing.typ"
#include "content/chapters/04-elasticity.typ"
#include "content/chapters/05-laptop-pull.typ"
#include "content/chapters/06-contribution-ledger.typ"
#include "content/chapters/07-trust-model.typ"
#include "content/chapters/08-spof.typ"

// Section 9: Individual sections (1 page per student = 5 pages)
#include "content/chapters/09-individual/index.typ"

// Appendix: The team log (after pagebreak, outside 15-page limit)
#include "content/appendix-team-log.typ"
