# Inventory scoring pack

`manifest.md` is the pack manifest: sha, build id, gates read at capture time, every frame with its role and sha256, the fixture declaration, the four declared contrast pairs with the seven that fail, and the resting-state sentence.

`fixture_states.sql` is the idempotent script that produced the data the frames show.

The frames themselves are delivered separately (19 PNGs, ~1 MB tar); they are not committed to the repository.
