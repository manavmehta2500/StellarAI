-- Stellar Roblox Studio Plugin — auto-connects to local Stellar bridge, supports multi-client (Studio+Blender)
-- No button needed: on Studio open it polls the local bridge automatically like Claude MCP.
-- Can see everything, create models with proper color/material, handle queued commands from MCP.
local HttpService = game:GetService("HttpService")
local Selection = game:GetService("Selection")
local RunService = game:GetService("RunService")

local BRIDGE_TOKEN = "CHANGE-ME-TO-A-LONG-RANDOM-SECRET" -- match settings.json bridge_token
local BRIDGE_BASE = "http://127.0.0.1:8765"
local POLL_INTERVAL = 1.0

-- UI setup (kept, but auto-connects without toggle)
local toolbar=plugin:CreateToolbar("Stellar")
local toggle=toolbar:CreateButton("Stellar","Stellar — auto-connected to local AI","")
local info=DockWidgetPluginGuiInfo.new(Enum.InitialDockState.Right,false,false,440,600,340,480)
local widget=plugin:CreateDockWidgetPluginGui("RobloxStudioLocalAI",info)
widget.Title="Stellar · Roblox Studio (auto-connected)"
local bg=Color3.fromRGB(20,24,33); local panel=Color3.fromRGB(29,35,47); local blue=Color3.fromRGB(81,140,255)
local frame=Instance.new("Frame"); frame.Size=UDim2.fromScale(1,1); frame.BackgroundColor3=bg; frame.Parent=widget
local pad=Instance.new("UIPadding"); pad.PaddingTop=UDim.new(0,12); pad.PaddingBottom=UDim.new(0,12); pad.PaddingLeft=UDim.new(0,12); pad.PaddingRight=UDim.new(0,12); pad.Parent=frame
local layout=Instance.new("UIListLayout"); layout.Padding=UDim.new(0,9); layout.SortOrder=Enum.SortOrder.LayoutOrder; layout.Parent=frame
local title=Instance.new("TextLabel"); title.Size=UDim2.new(1,0,0,34); title.BackgroundTransparency=1; title.Text="STELLAR — AUTO-CONNECTED"; title.TextColor3=Color3.fromRGB(235,241,255); title.TextXAlignment=Enum.TextXAlignment.Left; title.Font=Enum.Font.GothamBold; title.TextSize=16; title.LayoutOrder=1; title.Parent=frame
local subtitle=Instance.new("TextLabel"); subtitle.Size=UDim2.new(1,0,0,26); subtitle.BackgroundTransparency=1; subtitle.Text="Local · Auto-connects on Studio open · Multi-client (Studio+Blender)"; subtitle.TextColor3=Color3.fromRGB(154,168,190); subtitle.TextXAlignment=Enum.TextXAlignment.Left; subtitle.Font=Enum.Font.Gotham; subtitle.TextSize=11; subtitle.LayoutOrder=2; subtitle.Parent=frame
local function makeBox(name,placeholder,height,order)
 local box=Instance.new("TextBox"); box.Name=name; box.LayoutOrder=order; box.Size=UDim2.new(1,0,0,height); box.BackgroundColor3=panel; box.BorderSizePixel=0; box.TextColor3=Color3.fromRGB(235,239,247); box.PlaceholderColor3=Color3.fromRGB(135,148,170); box.PlaceholderText=placeholder; box.Text=""; box.ClearTextOnFocus=false; box.TextWrapped=true; box.MultiLine=true; box.TextXAlignment=Enum.TextXAlignment.Left; box.TextYAlignment=Enum.TextYAlignment.Top; box.Font=Enum.Font.Code; box.TextSize=14; box.Parent=frame; return box
end
local question=makeBox("Question","What do you want to build, fix, or understand?",74,3)
local context=makeBox("Context","Optional context: paste selected script, error, or Explorer hierarchy",96,4)
local includeScript=false
local includeButton=Instance.new("TextButton"); includeButton.LayoutOrder=5; includeButton.Size=UDim2.new(1,0,0,30); includeButton.BackgroundColor3=panel; includeButton.BorderSizePixel=0; includeButton.Text="＋ Include selected script as context (off)"; includeButton.TextColor3=Color3.fromRGB(190,204,225); includeButton.Font=Enum.Font.Gotham; includeButton.TextSize=12; includeButton.Parent=frame
includeButton.Activated:Connect(function()
 includeScript=not includeScript
 includeButton.Text=includeScript and "✓ Include selected script as context (on)" or "＋ Include selected script as context (off)"
 includeButton.TextColor3=includeScript and Color3.fromRGB(110,220,170) or Color3.fromRGB(190,204,225)
end)
local status=Instance.new("TextLabel"); status.LayoutOrder=6; status.Size=UDim2.new(1,0,0,26); status.BackgroundTransparency=1; status.Text="Connecting to local Stellar..."; status.TextColor3=Color3.fromRGB(164,181,206); status.TextXAlignment=Enum.TextXAlignment.Left; status.Font=Enum.Font.Gotham; status.TextSize=12; status.Parent=frame
local output=makeBox("Answer","Your answer will appear here. Also auto-executes MCP creations.",195,7)
local row=Instance.new("Frame"); row.LayoutOrder=8; row.Size=UDim2.new(1,0,0,38); row.BackgroundTransparency=1; row.Parent=frame
local rowLayout=Instance.new("UIListLayout"); rowLayout.FillDirection=Enum.FillDirection.Horizontal; rowLayout.Padding=UDim.new(0,8); rowLayout.Parent=row
local function makeButton(text,color,width)
 local b=Instance.new("TextButton"); b.Size=UDim2.new(width,-4,1,0); b.BackgroundColor3=color; b.BorderSizePixel=0; b.Text=text; b.TextColor3=Color3.new(1,1,1); b.Font=Enum.Font.GothamSemibold; b.TextSize=12; b.Parent=row; return b
end
local ask=makeButton("Ask local AI",blue,0.5)
local insert=makeButton("Insert into selected script",Color3.fromRGB(51,111,85),0.5)

-- Color helper: supports BrickColor names, "Bright blue", and RGB "255,100,0" or Color3
local function parseColor(c)
  if not c then return BrickColor.new("Medium stone grey") end
  if typeof(c)=="Color3" then return BrickColor.new(c) end
  local s=tostring(c)
  -- RGB comma
  local r,g,b=s:match("(%d+)%s*,%s*(%d+)%s*,%s*(%d+)")
  if r and g and b then
    local ok,bc=pcall(function() return BrickColor.new(Color3.fromRGB(tonumber(r),tonumber(g),tonumber(b))) end)
    if ok then return bc end
  end
  local ok,bc=pcall(function() return BrickColor.new(s) end)
  if ok then return bc end
  return BrickColor.new("Medium stone grey")
end

local function parseVec3(s, def)
  if not s then return def end
  if typeof(s)=="Vector3" then return s end
  local x,y,z=tostring(s):match("([%-%d%.]+)%s*,%s*([%-%d%.]+)%s*,%s*([%-%d%.]+)")
  if x and y and z then return Vector3.new(tonumber(x),tonumber(y),tonumber(z)) end
  return def
end

local function findInstance(pathStr)
  if not pathStr or pathStr=="" then return nil end
  local cur=game
  for part in string.gmatch(pathStr, "[^%.]+") do
    cur=cur:FindFirstChild(part)
    if not cur then return nil end
  end
  return cur
end

-- Command handlers (MCP queue) — makes models/color properly
local handlers={}
handlers.create_part=function(args)
  local parent=workspace
  if args.parent then
    parent=findInstance(args.parent) or workspace
  end
  local p=Instance.new(args.partType or "Part")
  p.Name=args.name or "StellarPart"
  p.Size=parseVec3(args.size, Vector3.new(4,1,2))
  p.Position=parseVec3(args.position, Vector3.new(0,5,0))
  p.Anchored=true
  if args.color then p.BrickColor=parseColor(args.color) end
  if args.material then pcall(function() p.Material=Enum.Material[args.material] end) end
  if args.transparency then p.Transparency=tonumber(args.transparency) or 0 end
  p.Parent=parent
  Selection:Set({p})
  return "Created "..p:GetFullName().." size "..tostring(p.Size).." color "..p.BrickColor.Name
end
handlers.create_model=function(args)
  local modelName=args.modelName or args.name or "StellarModel"
  local desc=tostring(args.description or ""):lower()
  local model=Instance.new("Model"); model.Name=modelName; model.Parent=workspace
  -- simple heuristic model gen: if desc contains house, make walls+roof; else scatter parts
  local function addPart(name,size,pos,color,mat)
    local p=Instance.new("Part"); p.Name=name; p.Size=size; p.Position=pos; p.Anchored=true; p.BrickColor=parseColor(color); p.Material=mat or Enum.Material.SmoothPlastic; p.Parent=model; return p
  end
  if desc:find("house") or desc:find("building") then
    local basePos=Vector3.new(0,3,0)
    addPart("Floor",Vector3.new(12,1,12), basePos, "Medium stone grey", Enum.Material.Concrete)
    addPart("Wall1",Vector3.new(12,6,0.5), Vector3.new(0,6,6), "Brick yellow")
    addPart("Wall2",Vector3.new(12,6,0.5), Vector3.new(0,6,-6), "Brick yellow")
    addPart("Wall3",Vector3.new(0.5,6,11), Vector3.new(-6,6,0), "Brick yellow")
    addPart("Wall4",Vector3.new(0.5,6,11), Vector3.new(6,6,0), "Brick yellow")
    addPart("Roof",Vector3.new(14,1,14), Vector3.new(0,10,0), args.color or "Bright red", Enum.Material.SmoothPlastic)
    if desc:find("window") then
      addPart("Window1",Vector3.new(2,2,0.6), Vector3.new(0,5,6), "Pastel Blue", Enum.Material.Glass).Transparency=0.3
      addPart("Window2",Vector3.new(2,2,0.6), Vector3.new(3,5,6), "Pastel Blue", Enum.Material.Glass).Transparency=0.3
    end
  elseif desc:find("car") or desc:find("vehicle") then
    addPart("Chassis",Vector3.new(6,1.5,3), Vector3.new(0,2,0), args.color or "Bright red")
    addPart("Wheel1",Vector3.new(1,1,0.5), Vector3.new(-2,1,1.5), "Black")
    addPart("Wheel2",Vector3.new(1,1,0.5), Vector3.new(2,1,1.5), "Black")
    addPart("Wheel3",Vector3.new(1,1,0.5), Vector3.new(-2,1,-1.5), "Black")
    addPart("Wheel4",Vector3.new(1,1,0.5), Vector3.new(2,1,-1.5), "Black")
  else
    -- generic: create 1-3 parts from desc keywords colors
    local col=args.color or (desc:find("blue") and "Bright blue" or desc:find("red") and "Bright red" or "Medium stone grey")
    addPart(modelName.."_Part1", parseVec3(args.size, Vector3.new(4,1,2)), parseVec3(args.position, Vector3.new(0,5,0)), col)
    if desc:find("tower") or desc:find("tall") then
      for i=2,4 do addPart(modelName.."_Part"..i, Vector3.new(2,2,2), Vector3.new(0,5+i*2,0), col) end
    end
  end
  Selection:Set({model})
  return "Created Model "..model:GetFullName().." with "..#model:GetChildren().." parts from '"..tostring(args.description).."'"
end
handlers.set_color=function(args)
  local inst=findInstance(args.path) or findInstance(args.instance) or Selection:Get()[1]
  if not inst then return "No instance found at "..tostring(args.path) end
  if inst:IsA("BasePart") then inst.BrickColor=parseColor(args.color) end
  if args.material then pcall(function() inst.Material=Enum.Material[args.material] end) end
  return "Set "..inst:GetFullName().." to "..inst.BrickColor.Name
end
handlers.set_property=function(args)
  local inst=findInstance(args.path)
  if not inst then return "Instance not found: "..tostring(args.path) end
  inst[args.property]=args.value
  return "Set "..args.property.." on "..inst:GetFullName()
end
handlers.list_workspace=function(args)
  local maxN=tonumber(args.max) or 30
  local out={}
  for i,child in ipairs(workspace:GetChildren()) do
    if i>maxN then break end
    table.insert(out, child.ClassName..": "..child.Name.." — "..child:GetFullName())
    -- show children one deep for context
    for _,gc in ipairs(child:GetChildren()) do
      if #out>maxN then break end
      table.insert(out, "  └ "..gc.ClassName..": "..gc.Name)
    end
  end
  return table.concat(out, "\n")
end
handlers.list_children=function(args)
  local inst=findInstance(args.path) or workspace
  local out={}
  for _,c in ipairs(inst:GetChildren()) do table.insert(out, c.ClassName..": "..c.Name) end
  return "Children of "..inst:GetFullName()..":\n"..table.concat(out, "\n")
end
handlers.exec_lua=function(args)
  local code=tostring(args.code or "")
  local fn,err=loadstring(code)
  if not fn then return "Lua compile error: "..tostring(err) end
  local ok,res=pcall(fn)
  if not ok then return "Lua runtime error: "..tostring(res) end
  return "Executed Lua: "..tostring(res)
end
handlers.delete=function(args)
  local inst=findInstance(args.path)
  if inst then inst:Destroy(); return "Deleted "..tostring(args.path) else return "Not found "..tostring(args.path) end
end

local function handleCommand(item)
  local cmd=tostring(item.command or ""):lower():gsub("%s+","_")
  local h=handlers[cmd]
  if not h then
    -- fallback: treat as create_part alias
    if cmd:find("create") or cmd:find("part") then h=handlers.create_part
    elseif cmd:find("color") then h=handlers.set_color
    elseif cmd:find("list") then h=handlers.list_workspace
    else return "Unknown command: "..tostring(item.command) end
  end
  local ok,res=pcall(function() return h(item.args or {}) end)
  if not ok then return "Handler error: "..tostring(res) end
  return res
end

-- Polling loop (auto-connect)
local connected=false
local isPolling=false
local function pollOnce()
  if isPolling then return end
  isPolling=true
  local ok,res=pcall(function()
    return HttpService:RequestAsync({
      Url=BRIDGE_BASE.."/studio/poll?token="..HttpService:UrlEncode(BRIDGE_TOKEN),
      Method="GET",
      Headers={["X-Bridge-Token"]=BRIDGE_TOKEN}
    })
  end)
  isPolling=false
  if not ok then
    if connected then status.Text="Local bridge lost — reopen Stellar app?"; status.TextColor3=Color3.fromRGB(255,120,120); connected=false end
    return
  end
  if not res.Success then
    local sc=res.StatusCode
    if sc==401 then status.Text="Bridge token mismatch — update BRIDGE_TOKEN"; status.TextColor3=Color3.fromRGB(255,180,80)
    elseif not connected then status.Text="Stellar bridge running, waiting..."; connected=true; status.TextColor3=Color3.fromRGB(110,220,170) end
    return
  end
  local dataOk,data=pcall(function() return HttpService:JSONDecode(res.Body) end)
  if not dataOk or not data then return end
  if data.command then
    local cmd=data.command
    status.Text="Executing: "..tostring(cmd.command).." ..."; status.TextColor3=Color3.fromRGB(255,210,90)
    local result=handleCommand(cmd)
    output.Text="[MCP] "..tostring(cmd.command).." → "..tostring(result)
    status.Text="Done: "..tostring(cmd.command); status.TextColor3=Color3.fromRGB(110,220,170)
    -- report result back to bridge
    pcall(function()
      HttpService:RequestAsync({
        Url=BRIDGE_BASE.."/studio/result",
        Method="POST",
        Headers={["Content-Type"]="application/json",["X-Bridge-Token"]=BRIDGE_TOKEN},
        Body=HttpService:JSONEncode({id=cmd.id, ok=true, result=result})
      })
    end)
  else
    if not connected then
      status.Text="Connected ✓ — ready for MCP creations"; status.TextColor3=Color3.fromRGB(110,220,170); connected=true
    end
  end
end

-- Health check then polling (auto-connect on open)
task.spawn(function()
  while true do
    local ok,res=pcall(function()
      return HttpService:RequestAsync({Url=BRIDGE_BASE.."/health", Method="GET"})
    end)
    if ok and res.Success then
      if not connected then status.Text="Connected ✓ — Stellar bridge ready"; status.TextColor3=Color3.fromRGB(110,220,170); connected=true end
    else
      status.Text="Start the Stellar app (bridge offline)"; status.TextColor3=Color3.fromRGB(164,181,206); connected=false
    end
    pollOnce()
    task.wait(POLL_INTERVAL)
  end
end)

-- Existing Ask/Insert
ask.Activated:Connect(function()
 if question.Text:gsub("%s","")=="" then status.Text="Enter a question first."; return end
 ask.Active=false; status.Text="Working on your computer..."
 local suppliedContext=context.Text
 if includeScript then
  local selected=Selection:Get(); local target=selected[1]
  if target and (target:IsA("Script") or target:IsA("LocalScript") or target:IsA("ModuleScript")) then
   suppliedContext=suppliedContext.."\n\nSelected script ("..target:GetFullName().."):\n"..target.Source:sub(1,12000)
  else
   status.Text="No Script/LocalScript/ModuleScript selected; sending only the typed context."
  end
 end
 local ok,response=pcall(function() return HttpService:RequestAsync({Url=BRIDGE_BASE.."/ask",Method="POST",Headers={ ["Content-Type"]="application/json",["X-Bridge-Token"]=BRIDGE_TOKEN },Body=HttpService:JSONEncode({question=question.Text,context=suppliedContext})}) end)
 ask.Active=true
 if not ok then status.Text="Could not connect. Start the app and enable Studio HTTP requests."; output.Text=tostring(response); return end
 local decoded,data=pcall(function() return HttpService:JSONDecode(response.Body) end)
 if not response.Success or not decoded then status.Text="Request failed ("..tostring(response.StatusCode)..")"; output.Text=response.Body; return end
 if data.error then status.Text="Local model error"; output.Text=data.error; return end
 output.Text=data.answer or "No answer returned."; status.Text="Ready · Verify generated code before running."
end)
insert.Activated:Connect(function()
 local chosen=Selection:Get(); local scriptObject=chosen[1]
 if not scriptObject or not (scriptObject:IsA("Script") or scriptObject:IsA("LocalScript") or scriptObject:IsA("ModuleScript")) then status.Text="Select a Script, LocalScript, or ModuleScript first."; return end
 local source=output.Text:gsub("^```[%w_-]*%s*",""):gsub("%s*```%s*$","")
 local ok,err=pcall(function() scriptObject.Source=source end)
 if ok then status.Text="Inserted into selected script. Review before running." else status.Text="Could not edit script: "..tostring(err) end
end)
toggle.Click:Connect(function() widget.Enabled=not widget.Enabled end)
-- auto-show on first run
widget.Enabled=true
