# Catalogue routing: the two specifications

Two documents, both in Arabic, both **specifications to deliver**. Neither describes what this
product already does, and neither claims a number was re-measured on his workbook - the counts are
his. When a lane gets the workbook, the first job is to re-derive those counts before anything is
built on them.

| File                                                    | What it is                                                                                                                               |
| ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `2026-12-24-spec-01-person-queue-and-reject-list-ar.md` | What the import shows a person, and what it rejects outright: the queue, the reject list, and the rule that decides which is which.      |
| `2026-12-24-spec-02-supplies-list-ar.md`                | The supplies list as a second catalogue concept: what a supply item is, what it deliberately is not, and how it tracks batch and expiry. |
| `2026-12-28-supplies-list-onepager-ar.md`                | The same decision on one page: the fields, what the supplies screen refuses to show, the routing rule, the 8,078 unclassified rows, and the three decisions that are the owner's. |

**Verbatim, unedited.** A correction belongs in a separate document that says what it corrects.

Two decisions inside them are worth knowing before reading: "medicine" in the queue is ROUTING
rather than data completion, because the line is whether a row carries an active and at what
strength - and the strength is what is missing, so a person choosing "medicine" is not making a
final classification. And the default when uncertain is the pharmacist queue, not supplies,
because a medicine buried in a supplies list is the more expensive mistake. Every row keeps a
decision fingerprint and nothing is deleted: a correction adds a decision rather than replacing one.
