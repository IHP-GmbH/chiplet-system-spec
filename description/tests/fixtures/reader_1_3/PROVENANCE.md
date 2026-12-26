# The connectivity form 1.3 reader

`src/` is the `description/src` tree of this repository at commit
6978c7b75469e77755d8259b581763413cd1466a, a byte copy: a reader whose
connectivity form is at 1.3 and knows no `instance_id`. It is kept here so
`tests/test_form_instance_id.py` can run that reader against a 1.4 form without
reaching into git history: a KiCad 1.4 form reads as its 1.3 twin, and a 1.4
classic form whose symbols carry an `instance_id` in place of `key` is refused.

Its `_vendor/chiplet_format_io` is that commit's copy (1.23.0), not the live
package's.

Each line of `SHA256SUMS` is a sha256 digest, two spaces and a path relative to
this directory; `__pycache__` is left out. After a deliberate edit to the copy,
regenerate it from this directory with

    find src -name __pycache__ -prune -o -type f -print | LC_ALL=C sort | xargs sha256sum > SHA256SUMS

Never refresh it from a newer tree: its point is that it is the 1.3 reader.
