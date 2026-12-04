function widget:GetInfo()
	return {
		name    = "PRO Replay Player Seek",
		desc    = "Timeline to jump forward and back in replays (added by PRO Replay Player while a replay runs)",
		author  = "PRO Replay Player",
		date    = "2026",
		license = "MIT",
		layer   = 1000000,
		enabled = true,
		-- Has its own speed buttons: BAR switches its "Replay buttons" off while this widget is there
		-- and back on by itself once it is gone (newer game versions; older ones show both).
		replaces = "Replay buttons",
	}
end

local CONFIG  = "LuaUI/Config/bar_replay_seek.txt"
local REQUEST = "LuaUI/Config/bar_replay_seek_request.txt"

local active = false
local length, target = 0, 0
local startTimer, quitTimer, statusTimer
local statusText, statusSeconds, lastSkip, bigText
local panel, bar, buttons = {}, {}, {}
local fontSize = 14
local mx, my = -1, -1
-- Position and size: Ctrl + drag moves the widget, Ctrl + mouse wheel resizes it (saved for the next replay).
local LAYOUT = "LuaUI/Config/bar_replay_seek_layout.txt"
local posX, posY, userScale = 0.74, 0.004, 0.67   -- centre x and bottom y as screen fractions
-- Until it is moved by hand, the widget sits at the bottom, right next to (left of) BAR's player list.
local autoPos = true
local dragging, dragDX, dragDY, listCheckTimer, lastListLeft

local function loadLayout()
	local f = io.open(LAYOUT, "r")
	if not f then return end
	local text = f:read("*a") or ""
	f:close()
	posX = tonumber(text:match("x=([%d%.%-]+)")) or posX
	posY = tonumber(text:match("y=([%d%.%-]+)")) or posY
	userScale = tonumber(text:match("scale=([%d%.]+)")) or userScale
	autoPos = text:match("auto=1") ~= nil or not text:match("x=")
end

local function saveLayout()
	local f = io.open(LAYOUT, "w")
	if not f then return end
	f:write(string.format("x=%.4f\ny=%.4f\nscale=%.3f\nauto=%d\n", posX, posY, userScale, autoPos and 1 or 0))
	f:close()
end

-- Left and bottom edge of BAR's player list (pixels), if it is shown.
local function playerListEdge()
	local api = WG and WG.advplayerlist_api
	if not (api and api.GetPosition) then return nil end
	local ok, p = pcall(api.GetPosition)
	if ok and type(p) == "table" and tonumber(p[2]) and p[2] > 0 then return p[2], tonumber(p[3]) or 0 end
	return nil
end

local function readConfig()
	local f = io.open(CONFIG, "r")
	if not f then return false end
	local text = f:read("*a") or ""
	f:close()
	length = tonumber(text:match("length=(%d+)")) or 0
	target = tonumber(text:match("target=(%d+)")) or 0
	return true
end

local function fmt(s)
	s = math.max(0, math.floor(s + 0.5))
	local h, m, sec = math.floor(s / 3600), math.floor(s / 60) % 60, s % 60
	if h > 0 then return string.format("%d:%02d:%02d", h, m, sec) end
	return string.format("%d:%02d", m, sec)
end

local function now() return Spring.GetGameFrame() / 30 end

local function inside(r, x, y) return r.x1 and x >= r.x1 and x <= r.x2 and y >= r.y1 and y <= r.y2 end

local function layout()
	local vsx, vsy = Spring.GetViewGeometry()
	local s = vsy / 1080 * 0.65 * userScale
	fontSize = math.max(12, math.floor(21 * s + 0.5))
	local bh, gap, pad = math.max(8, math.floor(26 * s)), math.max(2, math.floor(6 * s)), math.max(4, math.floor(8 * s))
	local barW = math.floor(math.min(vsx * 0.9, 760 * s))
	-- Row of speed buttons (replaces BAR's own replay buttons), the timeline above it.
	local sh = math.max(fontSize + 6, math.floor(26 * s))
	local totalH = pad + sh + gap + bh + fontSize + 4 * s + pad
	if autoPos then
		local left, bottom = playerListEdge()
		if left then
			lastListLeft = left
			posX = (left - math.max(4, 6 * s) - pad - barW / 2) / vsx
			posY = math.max(2, bottom) / vsy
		end
	end
	-- Keep it on screen
	local x = math.floor(posX * vsx - barW / 2)
	x = math.max(pad, math.min(vsx - barW - pad, x))
	local sy = math.floor(posY * vsy) + pad
	sy = math.max(pad, math.min(math.floor(vsy - totalH + pad), sy))
	posX = (x + barW / 2) / vsx
	posY = (sy - pad) / vsy
	local by = sy + sh + gap
	panel = { x1 = x - pad, y1 = sy - pad, x2 = x + barW + pad, y2 = by + bh + pad + fontSize + 4 * s }
	bar = { x1 = x, y1 = by + math.floor(bh * 0.3), x2 = x + barW, y2 = by + bh - math.floor(bh * 0.3), hy1 = by, hy2 = by + bh }
	local defs = { { "||", nil }, { "0.5x", 0.5 }, { "1x", 1 }, { "2x", 2 }, { "3x", 3 }, { "4x", 4 },
		{ "6x", 6 }, { "8x", 8 }, { "10x", 10 }, { "15x", 15 }, { "20x", 20 } }
	local bw = (barW - (#defs - 1) * gap) / #defs
	buttons = {}
	for i, d in ipairs(defs) do
		local bx = x + (i - 1) * (bw + gap)
		buttons[i] = { x1 = math.floor(bx), y1 = sy, x2 = math.floor(bx + bw), y2 = sy + sh, label = d[1], speed = d[2] }
	end
end

local function setStatus(text, seconds)
	statusText = text
	statusTimer = seconds and Spring.GetTimer() or nil
	statusSeconds = seconds
end

local function seek(sec)
	sec = math.floor(math.max(0, sec))
	if length > 0 then sec = math.min(sec, length) end
	local cur = now()
	-- Ignore clicks while a jump is still running or the replay has not started yet.
	if quitTimer or startTimer or Spring.GetGameFrame() < 30 then return end
	if lastSkip and Spring.DiffTimers(Spring.GetTimer(), lastSkip) < 2 then return end
	if sec > cur + 1 then
		lastSkip = Spring.GetTimer()
		Spring.SendCommands("skip " .. sec)
		setStatus("Jumping to " .. fmt(sec) .. " ...", 3)
	end
end

-- Icon size like current BAR: newer game versions enlarge the strategic icons with the screen resolution
-- (1.5x at 1080p) and screen shape. Older replays run their old game code without this, so the icons
-- look smaller than in normal games. Do the same here (same formula, so it changes nothing in new versions).
local function applyIconScale()
	local scale = Spring.GetConfigFloat("UnitIconScaleUI", 1)
	local vx, vy = Spring.GetViewGeometry()
	local s = scale * (1.5 - 0.5 * (math.min(math.max(vy, 720), 2160) - 1080) / 1080)
	s = s * (vx + vy) * 0.5 / math.max(vx, vy, 1) * 32 / 25
	Spring.SendCommands("iconscaleui " .. s)
	Spring.SetConfigFloat("UnitIconScaleUI", scale)   -- the command saves its value; keep the slider's
end
local iconTimer

function widget:Initialize()
	active = Spring.IsReplay() and readConfig()
	if not active then return end
	-- Tells PRO Replay Player that the game has loaded (its "Starting game" progress ends here).
	local sf = io.open("LuaUI/Config/bar_replay_seek_started.txt", "w")
	if sf then sf:write("started\n"); sf:close() end
	loadLayout()
	layout()
	applyIconScale()
	iconTimer = Spring.GetTimer()
	if target > 0 then
		startTimer = Spring.GetTimer()
		setStatus("Jumping to " .. fmt(target) .. " ...")
	end
end

function widget:ViewResize()
	if active then layout(); applyIconScale() end
end

function widget:Update()
	if not active then return end
	-- once more shortly after loading, in case the game's own options set the plain value again
	if iconTimer and Spring.DiffTimers(Spring.GetTimer(), iconTimer) > 3 then
		iconTimer = nil
		applyIconScale()
	end
	mx, my = Spring.GetMouseState()
	-- Follow the player list (it loads after this widget and changes width with the names shown).
	if autoPos and not dragging and (not listCheckTimer or Spring.DiffTimers(Spring.GetTimer(), listCheckTimer) > 0.5) then
		listCheckTimer = Spring.GetTimer()
		local left = playerListEdge()
		if left and left ~= lastListLeft then layout() end
	end
	-- After a restart: wait until the replay is really running (skipping during the
	-- start phase can hang the game), then jump to the target time.
	if startTimer then
		local frame = Spring.GetGameFrame()
		if frame == 0 then
			startTimer = Spring.GetTimer()
		elseif frame >= 60 and Spring.DiffTimers(Spring.GetTimer(), startTimer) > 2 then
			startTimer = nil
			lastSkip = Spring.GetTimer()
			Spring.SendCommands("skip " .. target)
			setStatus("Jumping to " .. fmt(target) .. " ...", 3)
		end
	end
	if quitTimer and Spring.DiffTimers(Spring.GetTimer(), quitTimer) > 1.2 then
		quitTimer = nil
		Spring.SendCommands("quitforce")
	end
	if statusTimer and Spring.DiffTimers(Spring.GetTimer(), statusTimer) > statusSeconds then
		statusTimer, statusText = nil, nil
	end
end

function widget:IsAbove(x, y)
	return active and inside(panel, x, y)
end

function widget:GetTooltip(x, y)
	return "PRO Replay Player: click a later point on the bar to jump forward, buttons set the replay speed.\nCtrl + drag: move   -   Ctrl + mouse wheel: bigger / smaller"
end

function widget:MousePress(x, y, button)
	if not active or not inside(panel, x, y) then return false end
	if button ~= 1 then return true end
	local _, ctrl = Spring.GetModKeyState()
	if ctrl then
		local vsx, vsy = Spring.GetViewGeometry()
		dragging = true
		autoPos = false    -- moved by hand: stays where it is put
		dragDX, dragDY = posX * vsx - x, posY * vsy - y
		return true
	end
	for _, b in ipairs(buttons) do
		if inside(b, x, y) then
			local _, _, paused = Spring.GetGameSpeed()
			if not b.speed and Spring.GetGameFrame() < 1 then
				-- Before the game starts: skip the wait until the start (like BAR's own replay buttons)
				Spring.SendCommands("skip 1")
			elseif b.speed then
				Spring.SendCommands("setspeed " .. b.speed)
				if paused then Spring.SendCommands("pause 0") end
			else
				Spring.SendCommands("pause " .. (paused and "0" or "1"))
			end
			return true
		end
	end
	if length > 0 and x >= bar.x1 and x <= bar.x2 and y >= bar.hy1 and y <= bar.hy2 then
		seek((x - bar.x1) / (bar.x2 - bar.x1) * length)
	end
	return true
end

function widget:MouseMove(x, y, dx, dy, button)
	if not dragging then return end
	local vsx, vsy = Spring.GetViewGeometry()
	posX, posY = (x + dragDX) / vsx, (y + dragDY) / vsy
	layout()
end

function widget:MouseRelease(x, y, button)
	if dragging then
		dragging = false
		saveLayout()
	end
	return false
end

function widget:MouseWheel(up, value)
	if not active then return false end
	local x, y = Spring.GetMouseState()
	if not inside(panel, x, y) then return false end
	local _, ctrl = Spring.GetModKeyState()
	if not ctrl then return false end
	userScale = math.max(0.4, math.min(2.5, userScale * (up and 1.1 or 1 / 1.1)))
	layout()
	saveLayout()
	return true
end

function widget:DrawScreen()
	if not active then return end
	if bigText then
		local vsx, vsy = Spring.GetViewGeometry()
		gl.Color(0, 0, 0, 0.75)
		gl.Rect(0, vsy * 0.45, vsx, vsy * 0.55)
		gl.Color(1, 0.85, 0.5, 1)
		gl.Text(bigText, vsx / 2, vsy / 2, fontSize * 1.6, "cvo")
		return
	end
	if Spring.IsGUIHidden() then return end
	local cur = now()
	gl.Color(0, 0, 0, 0.6)
	gl.Rect(panel.x1, panel.y1, panel.x2, panel.y2)

	local userSpeed, _, paused = Spring.GetGameSpeed()
	local pregame = Spring.GetGameFrame() < 1
	for _, b in ipairs(buttons) do
		local current = (b.speed == nil and (paused or pregame)) or (b.speed ~= nil and not paused and math.abs((userSpeed or 1) - b.speed) < 0.01)
		if current then gl.Color(0.9, 0.62, 0.2, 1)
		elseif inside(b, mx, my) then gl.Color(0.45, 0.36, 0.2, 0.95)
		else gl.Color(0.22, 0.22, 0.22, 0.95) end
		gl.Rect(b.x1, b.y1, b.x2, b.y2)
		if current then gl.Color(0, 0, 0, 1) else gl.Color(1, 1, 1, 1) end
		local label = (not b.speed and pregame) and "skip" or b.label
		gl.Text(label, (b.x1 + b.x2) / 2, (b.y1 + b.y2) / 2, fontSize, "cv")
	end

	gl.Color(0.25, 0.25, 0.25, 0.95)
	gl.Rect(bar.x1, bar.y1, bar.x2, bar.y2)
	if length > 0 then
		local frac = math.min(1, cur / length)
		gl.Color(0.9, 0.62, 0.2, 1)
		gl.Rect(bar.x1, bar.y1, bar.x1 + (bar.x2 - bar.x1) * frac, bar.y2)
		if mx > bar.x1 + (bar.x2 - bar.x1) * frac and mx <= bar.x2 and my >= bar.hy1 and my <= bar.hy2 then
			local hx = math.floor(mx)
			gl.Color(1, 1, 1, 0.9)
			gl.Rect(hx - 1, bar.hy1, hx + 1, bar.hy2)
			gl.Text(fmt((mx - bar.x1) / (bar.x2 - bar.x1) * length), hx, bar.hy2 + fontSize * 0.25, fontSize, "c")
		end
	end

	gl.Color(1, 1, 1, 1)
	local timeText = fmt(cur) .. (length > 0 and (" / " .. fmt(length)) or "")
	gl.Text(timeText, bar.x1, bar.hy2 + fontSize * 0.25, fontSize, "")
	if statusText then
		gl.Text(statusText, bar.x2, bar.hy2 + fontSize * 0.25, fontSize, "r")
	end
end
