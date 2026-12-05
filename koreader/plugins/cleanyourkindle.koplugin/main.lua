--[[
CleanYourKindle inside KOReader: Tools > CleanYourKindle.

Everything the KUAL menu did, so daily use needs only KOReader:
sleep screen (anime wallpapers / dashboard / book cover), show the dashboard, free books,
Amazon update blocking, and a way back to Amazon's reader for books bought there.
Files live in /mnt/us/cleanyourkindle/ and are put there by `ckindle` on the computer.
]]

local ConfirmBox = require("ui/widget/confirmbox")
local Event = require("ui/event")
local InfoMessage = require("ui/widget/infomessage")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local lfs = require("libs/libkoreader-lfs")
local _ = require("gettext")

local BASE = "/mnt/us/cleanyourkindle"
local WALLPAPERS = BASE .. "/wallpapers"
local SLIDES = BASE .. "/slides"
local DASHBOARD = BASE .. "/dashboard.png"
local SLEEP_FILE = BASE .. "/sleep"
local OTA_BLOCKER = "/mnt/us/update.bin.tmp.partial"
local BOOT_FLAG = BASE .. "/boot-koreader"
local BOOT_CONF = "/etc/upstart/cleanyourkindle-boot.conf"
local BOOTCTL = "/mnt/us/extensions/cleanyourkindle/bin/bootctl.sh"
local HANDOFF = "/mnt/us/extensions/cleanyourkindle/bin/usb-handoff.sh"

local CleanYourKindle = WidgetContainer:extend{
    name = "cleanyourkindle",
    is_doc_only = false,
}

local function exists(path)
    return lfs.attributes(path, "mode") ~= nil
end

local function countImages(dir)
    local n = 0
    if lfs.attributes(dir, "mode") ~= "directory" then return 0 end
    for f in lfs.dir(dir) do
        local lower = f:lower()
        if not f:match("^%.") and (lower:match("%.png$") or lower:match("%.jpe?g$")) then
            n = n + 1
        end
    end
    return n
end

local function say(text)
    UIManager:show(InfoMessage:new{ text = text, timeout = 3 })
end

local function sleepMode()
    local S = G_reader_settings
    local t = S:readSetting("screensaver_type")
    if t == "random_image" and S:readSetting("screensaver_dir") == SLIDES then
        return "slides"
    elseif t == "random_image" and S:readSetting("screensaver_dir") == WALLPAPERS then
        return "wallpapers"
    elseif t == "document_cover" and S:readSetting("screensaver_document_cover") == DASHBOARD then
        return "dashboard"
    elseif t == "cover" then
        return "cover"
    end
    return t
end

local function setSleep(mode)
    if mode == "slides" then
        -- KOReader's own "cycle images in order": the next slide on every sleep.
        G_reader_settings:saveSetting("screensaver_type", "random_image")
        G_reader_settings:saveSetting("screensaver_dir", SLIDES)
        G_reader_settings:makeTrue("screensaver_cycle_images_alphabetically")
    elseif mode == "wallpapers" then
        G_reader_settings:saveSetting("screensaver_type", "random_image")
        G_reader_settings:saveSetting("screensaver_dir", WALLPAPERS)
        G_reader_settings:makeFalse("screensaver_cycle_images_alphabetically")
    elseif mode == "dashboard" then
        -- A single image is shown through "document_cover" pointed at the image file.
        G_reader_settings:saveSetting("screensaver_type", "document_cover")
        G_reader_settings:saveSetting("screensaver_document_cover", DASHBOARD)
    else
        G_reader_settings:saveSetting("screensaver_type", "cover")
    end
    G_reader_settings:saveSetting("screensaver_show_message", false)
    -- Keep the start-up patch in step, so it does not switch this back.
    G_reader_settings:saveSetting("cleanyourkindle_sleep_applied", mode)
    lfs.mkdir(BASE)
    local f = io.open(SLEEP_FILE, "w")
    if f then
        f:write(mode, "\n")
        f:close()
    end
end

-- Image files in a folder, sorted the way KOReader's cycling sorts them (names are 01-, 02-, …).
local function listImages(dir, png_only)
    local out = {}
    if lfs.attributes(dir, "mode") ~= "directory" then return out end
    for f in lfs.dir(dir) do
        local lower = f:lower()
        if not f:match("^%.") and (lower:match("%.png$") or (not png_only and lower:match("%.jpe?g$"))) then
            table.insert(out, f)
        end
    end
    table.sort(out)
    return out
end

local function copyFile(src, dst)
    local i = io.open(src, "rb")
    if not i then return false end
    local data = i:read("*a")
    i:close()
    local tmp = dst .. ".part"
    local o = io.open(tmp, "wb")
    if not o then return false end
    o:write(data)
    o:close()
    return os.rename(tmp, dst)
end

-- A "NN-wallpaper.png" slide is a slot. When the slide KOReader will show at the next sleep is a
-- slot, copy the next anime wallpaper into it: one small file copy, only when needed.
local function fillNextWallpaperSlot()
    if sleepMode() ~= "slides" then return end
    local slides = listImages(SLIDES)
    if #slides == 0 then return end
    local next_i = (G_reader_settings:readSetting("screensaver_cycle_index", 0) % #slides) + 1
    local slot = slides[next_i]
    if not slot:match("%-wallpaper%.png$") then return end
    local walls = listImages(WALLPAPERS, true)
    if #walls == 0 then return end
    local w = (G_reader_settings:readSetting("cleanyourkindle_wp_index", 0) % #walls) + 1
    if copyFile(WALLPAPERS .. "/" .. walls[w], SLIDES .. "/" .. slot) then
        G_reader_settings:saveSetting("cleanyourkindle_wp_index", w)
    end
end

-- KOReader keeps the Kindle's storage to itself (it runs from it), so plugging in a computer
-- does nothing while it is open. Offer to step aside; usb-handoff.sh brings KOReader back after.
local function shareWithComputer()
    if not exists(HANDOFF) then
        say(_("Missing usb-handoff.sh: run ckindle on your computer once over Wi-Fi, or exit KOReader."))
        return
    end
    os.execute("cp " .. HANDOFF .. " /tmp/cyk-handoff.sh")
    os.execute("(command -v setsid >/dev/null 2>&1 && setsid /bin/sh /tmp/cyk-handoff.sh || /bin/sh /tmp/cyk-handoff.sh)"
        .. " </dev/null >/dev/null 2>&1 &")
    UIManager:broadcastEvent(Event:new("Exit"))
end

local usb_hooked = false
local function hookUsb()
    local Device = require("device")
    if usb_hooked or not Device:isKindle() or type(Device.usbPlugIn) ~= "function" then return end
    usb_hooked = true
    local orig = Device.usbPlugIn
    Device.usbPlugIn = function(dev, ...)
        orig(dev, ...)
        if G_reader_settings:isFalse("cleanyourkindle_usb_prompt") then return end
        UIManager:show(ConfirmBox:new{
            text = _("Connected to a computer?\n\nShare the Kindle with it, so ckindle can add books and wallpapers. KOReader comes back by itself when you unplug."),
            ok_text = _("Share with computer"),
            cancel_text = _("Just charging"),
            ok_callback = shareWithComputer,
        })
    end
end

function CleanYourKindle:init()
    self.ui.menu:registerToMainMenu(self)
    hookUsb()
end

-- Fired by KOReader after every wake-up. Prepare the slide for the next sleep now, while awake.
function CleanYourKindle:onResume()
    pcall(fillNextWallpaperSlot)
end

function CleanYourKindle:showDashboard()
    if not exists(DASHBOARD) then
        say(_("No dashboard yet. On your computer run:\n./ckindle dashboard"))
        return
    end
    local ImageViewer = require("ui/widget/imageviewer")
    UIManager:show(ImageViewer:new{
        file = DASHBOARD,
        fullscreen = true,
        with_title_bar = false,
    })
end

function CleanYourKindle:freeBooks()
    if self.ui.opds then
        self.ui.opds:onShowOPDSCatalog()
    else
        say(_("Open the library first (the free-book stores live there)."))
    end
end

function CleanYourKindle:sleepItem(mode, label, needs)
    return {
        text_func = function()
            if mode == "wallpapers" then
                return label .. " (" .. countImages(WALLPAPERS) .. ")"
            elseif mode == "slides" then
                return label .. " (" .. countImages(SLIDES) .. ")"
            end
            return label
        end,
        checked_func = function() return sleepMode() == mode end,
        radio = true,
        callback = function()
            if needs and not needs() then return end
            setSleep(mode)
        end,
    }
end

function CleanYourKindle:addToMainMenu(menu_items)
    menu_items.cleanyourkindle = {
        text = _("CleanYourKindle"),
        sorting_hint = "tools",
        sub_item_table = {
            {
                text = _("Sleep screen"),
                sub_item_table = {
                    self:sleepItem("slides", _("Slides (next one each sleep)"), function()
                        if #listImages(SLIDES) == 0 then
                            say(_("No slides yet. On your computer run:\n./ckindle slides"))
                            return false
                        end
                        return true
                    end),
                    self:sleepItem("wallpapers", _("Anime wallpapers"), function()
                        if countImages(WALLPAPERS) == 0 then
                            say(_("No wallpapers yet. On your computer run:\n./ckindle wallpapers --search \"one piece\""))
                            return false
                        end
                        return true
                    end),
                    self:sleepItem("dashboard", _("Dashboard"), function()
                        if not exists(DASHBOARD) then
                            say(_("No dashboard yet. On your computer run:\n./ckindle dashboard"))
                            return false
                        end
                        return true
                    end),
                    self:sleepItem("cover", _("Cover of the book I'm reading")),
                },
            },
            {
                text = _("Show dashboard"),
                callback = function() self:showDashboard() end,
            },
            {
                text = _("Get free books"),
                help_text = _("Project Gutenberg, Standard Ebooks, ManyBooks and the Internet Archive. Needs Wi-Fi."),
                callback = function() self:freeBooks() end,
            },
            {
                text = _("Block Amazon updates"),
                help_text = _("An Amazon update can remove the jailbreak. Keep this on."),
                checked_func = function() return exists(OTA_BLOCKER) end,
                callback = function()
                    if exists(OTA_BLOCKER) then
                        UIManager:show(ConfirmBox:new{
                            text = _("Allow Amazon updates? An update can remove the jailbreak."),
                            ok_text = _("Allow"),
                            ok_callback = function() os.execute("rm -rf " .. OTA_BLOCKER) end,
                        })
                    else
                        os.remove("/mnt/us/update.bin")
                        lfs.mkdir(OTA_BLOCKER)
                    end
                end,
            },
            {
                text = _("Open KOReader when the Kindle starts"),
                help_text = _("Safe to undo: an empty file named STOCK on the Kindle (next to 'documents') always starts the normal Amazon home screen."),
                checked_func = function()
                    return exists(BOOT_FLAG) and exists(BOOT_CONF)
                end,
                callback = function(touchmenu_instance)
                    local on = exists(BOOT_FLAG) and exists(BOOT_CONF)
                    local ok = os.execute("/bin/sh " .. BOOTCTL .. (on and " off" or " on") .. " >/dev/null 2>&1")
                    if ok ~= 0 and ok ~= true then
                        say(_("Could not change the start-up setting."))
                    elseif on then
                        say(_("The Kindle will start on the Amazon home screen."))
                    else
                        say(_("KOReader will open when the Kindle starts."))
                    end
                    if touchmenu_instance then touchmenu_instance:updateItems() end
                end,
            },
            {
                text = _("Ask to share with a computer when plugged in"),
                checked_func = function() return not G_reader_settings:isFalse("cleanyourkindle_usb_prompt") end,
                callback = function()
                    G_reader_settings:flipNilOrTrue("cleanyourkindle_usb_prompt")
                end,
            },
            {
                text = _("Share with computer now"),
                callback = shareWithComputer,
            },
            {
                text = _("Amazon reader (books bought from Amazon)"),
                help_text = _("Books bought from Amazon are copy-protected and only open in Amazon's reader."),
                separator = true,
                callback = function()
                    UIManager:show(ConfirmBox:new{
                        text = _("Close KOReader and go to Amazon's library?"),
                        ok_text = _("Go"),
                        ok_callback = function()
                            UIManager:broadcastEvent(Event:new("Exit"))
                        end,
                    })
                end,
            },
        },
    }
end

return CleanYourKindle
