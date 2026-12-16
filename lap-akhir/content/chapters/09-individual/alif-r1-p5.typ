#import "../../../template/lib.typ": fill, member-section

#member-section(
  name: "Alif",
  role-summary: "R1 (DC Operations) & P5 (Metering for PaaS and SaaS)",
  built: [
    #fill[One-page narrative of what you built for Part 1 (R1: host-ID/address plan, `<hub>` setup, spoke onboarding, node runbook, lost-laptop recovery) and Part 2 (P5: `vdc_meter.py` command metrics for PaaS app-hours, requests per app, and usage per SaaS customer, reconciled across all three levels).]
  ],
  wrong: [
    #fill[What went wrong during implementation and lab testing (e.g., MTU/WireGuard issues, spoke heartbeat drops, metric label mismatches) and how you fixed it.]
  ],
  learned: [
    #fill[What you learned from running multi-laptop DC operations and building three-level cloud usage metering.]
  ],
)
