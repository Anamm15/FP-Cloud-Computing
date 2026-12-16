#import "../../../template/lib.typ": fill, member-section

#member-section(
  name: "Hafizh",
  role-summary: "R4 (Metering and Billing) & P2 (PaaS IaC and CI/CD, Owner 2)",
  built: [
    #fill[One-page narrative of what you built for Part 1 (R4: IDR flavor pricing, `vdc_meter.py` VM/container/tunnel metrics, usage reports, invoices, audit log) and Part 2 (P2: declarative IaC with `vdc.py` + Ansible `site.yml`, self-hosted runner, infrastructure idempotence checks, and application CI/CD with staging smoke tests and rollback).]
  ],
  wrong: [
    #fill[What went wrong during implementation and lab testing (e.g., sampling interval edge cases, GHCR image pull permissions, Ansible check-mode idempotence) and how you fixed it.]
  ],
  learned: [
    #fill[What you learned from cloud billing verification and building idempotent CI/CD pipelines.]
  ],
)
