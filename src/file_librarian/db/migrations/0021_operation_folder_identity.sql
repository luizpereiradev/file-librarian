-- 0021: the identity of the folder a move took an item from: its inode
-- (src_parent_ino), with the device (src_parent_dev) and the volume's UUID
-- (src_parent_volume, stable across remounts, where the device number is
-- not), so `flib undo` puts it back only into that very folder, never through
-- a folder swapped for a symlink or replaced since; and of the item a
-- cross-volume copy started from (copy_item_dev, copy_item_ino), so recovery
-- deletes a source moved aside (`.flib-<key>.delete`) only while it is still
-- that entry. NULL on older rows: undo then requires every folder on the way
-- to the original folder to be a real folder of this account's (or the
-- system's), and recovery keeps a source moved aside by an undo.

ALTER TABLE operations ADD COLUMN src_parent_dev INTEGER;
ALTER TABLE operations ADD COLUMN src_parent_ino INTEGER;
ALTER TABLE operations ADD COLUMN src_parent_volume TEXT;
ALTER TABLE operations ADD COLUMN copy_item_dev INTEGER;
ALTER TABLE operations ADD COLUMN copy_item_ino INTEGER;
