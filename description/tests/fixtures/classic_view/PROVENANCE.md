# Provenance

Every file here is written for `tests/test_classic_view.py`. `system.chiplet` is
hand-written. The two die folders under `dies/` are `tests/source_dies.write_die`'s
output, and `test_the_fixture_dies_are_the_test_writer_s` checks their bytes
against it. `view.json` is `classic_view(system.chiplet)`, and
`test_the_kept_view_is_what_classic_view_writes` checks that it still is.
