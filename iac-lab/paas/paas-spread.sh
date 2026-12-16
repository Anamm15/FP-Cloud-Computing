#!/bin/sh
# Scheduler plug-in installed through cluster.sh sched install.
# Scope group anti-affinity to PaaS container-host requests.
exec awk '
{
  for (key in field) delete field[key]
  for (i = 2; i <= NF; i++) {
    eq = index($i, "=")
    if (eq) field[substr($i, 1, eq - 1)] = substr($i, eq + 1)
  }
}
$1 == "REQUEST" {
  strict = field["hint_paas_spoke"] == "required"
  required = field["vcpus"] + 0
  avoid = ":" field["hint_avoid_1"] ":" field["hint_avoid_2"] ":" field["hint_avoid_3"] ":"
}
$1 == "NODE" && field["safe"] == "1" {
  if (strict && (field["name"] == "hub" || field["group_guests"] + 0 > 0 ||
                 index(avoid, ":" field["name"] ":"))) next
  if (strict && field["cpus"] != "-" && field["booked_vcpus"] + required > field["cpus"] * 4) next
  headroom = field["mem_total"] - field["reserve"] - field["booked_mem"]
  if (!best || headroom > best_ram || (headroom == best_ram && field["name"] < best)) {
    best = field["name"]
    best_ram = headroom
  }
}
END {
  if (best) print "CHOICE", best
  else print "NONE no eligible spoke with capacity"
  exit (best ? 0 : 2)
}'
