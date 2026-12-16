# Phase 9 Final Report - Typst Template

Template laporan akhir **Phase 9** dalam bahasa Inggris (maksimal **15 halaman + Appendix**), menggunakan tipografi hitam-putih, margin, spasi, dan footer nomor halaman bolak-balik ala `proposal-TA-typst-formatter`.

## Struktur Folder (Sesuai Ketentuan Phase 9)

```text
lap-akhir/
├── main.typ                        # Entrypoint (Sections 1-9 <= 15 hal + Appendix)
├── data.yaml                       # Data judul, anggota, NRP, role, dan institusi
├── template/
│   ├── template.typ                # Margin 3/2/3/2.5 cm, tanpa header, footer ganjil-kanan/genap-kiri, 12pt serif
│   ├── headz.typ                   # Heading tanpa nomor untuk Appendix
│   ├── components.typ              # Header halaman 1, tabel hitam-putih (#D9D9D9), member-section
│   └── lib.typ                     # Re-export helper template
├── content/
│   ├── chapters/
│   │   ├── 01-architecture.typ         # 1. Architecture (diagram 4 layer + API calls)
│   │   ├── 02-nist-matrix.typ          # 2. The five characteristics x the layers
│   │   ├── 03-catalog-pricing.typ      # 3. Service catalog and pricing
│   │   ├── 04-elasticity.typ           # 4. Elasticity (rule, graph, limits)
│   │   ├── 05-laptop-pull.typ          # 5. The laptop pull (5 pertanyaan wajib)
│   │   ├── 06-contribution-ledger.typ  # 6. Contribution ledger (hosted vs used, fairness)
│   │   ├── 07-trust-model.typ          # 7. Trust model (join token, id_lab, root spoke)
│   │   ├── 08-spof.typ                 # 8. Single points of failure (hub, hub host, switch)
│   │   └── 09-individual/              # 9. Individual sections (1 halaman per mahasiswa)
│   │       ├── index.typ
│   │       ├── alif-r1-p5.typ
│   │       ├── iqy-r2-p1.typ
│   │       ├── anam-r3-p3.typ
│   │       ├── hafizh-r4-p2.typ
│   │       └── alvin-r5-p4.typ
│   └── appendix-team-log.typ       # Appendix: The team log (date, who, command, why)
└── assets/                         # Tempat menyimpan grafik load test (elasticity-graph.png)
```

## Cara Compile ke PDF

Jalankan di folder `lap-akhir/`:

```bash
# Mengompilasi main.typ menjadi report.pdf di root repo
typst compile main.typ ../report.pdf
```
