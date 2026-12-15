---
name: Scheduled Space
description: Declarative MCS schedule manifest; run it with the SDK ScheduleService.
runtime: strict
---

# Scheduled Space

The `main.mcs` file declares a schedule and the method it invokes. The
reference host stores schedule records but does not run a timer loop; a host
that needs timed execution calls `ScheduleService.scan_due_tasks`.
