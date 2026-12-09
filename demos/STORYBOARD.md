# Catalog agent demos

The cuts share a CLI panel, a reading note, and a progress fill using `stat-bars-and-fills`. A hard cut marks each transition in the recorded session. Titles and reading notes follow the actual evidence selected in `source/*.edit.json`.

| Cut | Start | Visible evidence |
|---|---:|---|
| Lookup and disambiguation | 0 s | Clerk asks for the material, product ID, and unit price. |
| | 8 s | Search shows brass and nylon PG16 options and asks the clerk to choose. |
| | 29 s | Clerk chooses brass. Detail lookup returns P-0018 and the catalog fields. |
| Batch addition and merge | 0 s | Clerk asks for five glands and three bolts in one turn. |
| | 16 s | Readback shows the shortlist is empty while the batch waits. |
| | 31 s | The brass choice releases both lines at MYR 13.30. |
| | 54 s | Two more glands merge into P-0018. Readback shows seven glands, three bolts, and MYR 16.40. |
| Error and state readback | 0 s | Initial shortlist shows the two saved quantities and MYR 16.40. |
| | 14 s | The assistant responds to the invalid negative quantity. |
| | 28 s | Final readback shows the same product IDs, quantities, and total. |
