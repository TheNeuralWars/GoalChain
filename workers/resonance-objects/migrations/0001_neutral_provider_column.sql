-- Rename existing preview column without deleting candidate data.
ALTER TABLE candidates RENAME COLUMN printful_sync_id TO provider_sync_id;
