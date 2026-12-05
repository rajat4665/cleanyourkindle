--[[
CleanYourKindle: KOReader defaults for a cleaner, modern home screen.

Installed to /mnt/us/koreader/patches/ by `ckindle setup` or `ckindle install-extras`.
It only fills in settings you have NOT changed yourself, so anything you pick in
KOReader's own menus wins. Delete this file to stop it.
]]

local logger = require("logger")
local S = G_reader_settings
if not S then return end

local DASHBOARD = "/mnt/us/cleanyourkindle/dashboard.png"

local defaults = {
    -- Open straight into the library, shown as a cover grid (CoverBrowser plugin).
    start_with = "filemanager",
    home_dir = "/mnt/us/documents",
    lock_home_folder = true,
    filemanager_display_mode = "mosaic_image",
    history_display_mode = "mosaic_image",
    collection_display_mode = "mosaic_image",
    -- Sleep screen = your dashboard (falls back to the book cover if it is missing).
    screensaver_type = "image_file",
    screensaver_image = DASHBOARD,
    screensaver_show_message = false,
    screensaver_stretch_images = false,
    -- Reading comfort.
    show_file_in_bold = "opened",
    statistics_enabled = true,   -- feeds the dashboard's Reading widget
}

local f = io.open(DASHBOARD, "r")
if f then f:close() else
    -- No dashboard pushed yet: leave the sleep screen alone so a later run can set it.
    defaults.screensaver_type = nil
    defaults.screensaver_image = nil
    defaults.screensaver_show_message = nil
    defaults.screensaver_stretch_images = nil
end

local changed = 0
for key, value in pairs(defaults) do
    if S:hasNot(key) then
        S:saveSetting(key, value)
        changed = changed + 1
    end
end
if changed > 0 then
    logger.info("cleanyourkindle: applied", changed, "UI defaults")
end
