#import "../../../template/lib.typ": fill, member-section

#member-section(
  name: "Anam",
  role-summary: "R3 (Service Catalog) & P3 (PaaS Router and Scaling)",
  built: [
    #fill[One-page narrative of what you built for Part 1 (R3: tenants, accounts, quotas, flavors, images, one-page catalog, `vdc-containers` integration with `vdc-portal`) and Part 2 (P3: per-app Nginx router, replica distribution across physical hosts, RPS autoscaling loop, and moving apps off lost hosts).]
  ],
  wrong: [
    #fill[What went wrong during implementation and lab testing (e.g., Alpine Docker provisioning/cache issues, Nginx upstream draining, scaling oscillation) and how you fixed it.]
  ],
  learned: [
    #fill[What you learned from designing self-service cloud catalogs and request-driven autoscaling.]
  ],
)
