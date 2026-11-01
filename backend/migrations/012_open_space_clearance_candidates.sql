-- Allow conservative geometry-clearance candidates when Dynamic World misses a
-- visually open major area. These remain explicitly unclassified and require review.

ALTER TABLE open_space_areas
    DROP CONSTRAINT IF EXISTS open_space_areas_land_cover_class_check;

ALTER TABLE open_space_areas
    ADD CONSTRAINT open_space_areas_land_cover_class_check
    CHECK (land_cover_class IN (
        'trees', 'grass', 'flooded_vegetation', 'crops',
        'shrub_and_scrub', 'bare', 'unclassified_open'
    ));
