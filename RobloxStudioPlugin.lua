-- Roblox Studio companion plugin for Stellar (optional integration).
-- Set BRIDGE_TOKEN to match settings.json once, then save as a local plugin.
local HttpService=game:GetService("HttpService")
local Selection=game:GetService("Selection")
local URL="http://127.0.0.1:8765/ask"
local BRIDGE_TOKEN="CHANGE-ME-TO-A-LONG-RANDOM-SECRET"
local toolbar=plugin:CreateToolbar("Stellar")
local toggle=toolbar:CreateButton("Stellar","Open the local Stellar assistant","")
local info=DockWidgetPluginGuiInfo.new(Enum.InitialDockState.Right,false,false,440,590,340,450)
local widget=plugin:CreateDockWidgetPluginGui("RobloxStudioLocalAI",info)
widget.Title="Stellar · Roblox Studio"
local bg=Color3.fromRGB(20,24,33); local panel=Color3.fromRGB(29,35,47); local blue=Color3.fromRGB(81,140,255)
local frame=Instance.new("Frame"); frame.Size=UDim2.fromScale(1,1); frame.BackgroundColor3=bg; frame.Parent=widget
local pad=Instance.new("UIPadding"); pad.PaddingTop=UDim.new(0,12); pad.PaddingBottom=UDim.new(0,12); pad.PaddingLeft=UDim.new(0,12); pad.PaddingRight=UDim.new(0,12); pad.Parent=frame
local layout=Instance.new("UIListLayout"); layout.Padding=UDim.new(0,9); layout.SortOrder=Enum.SortOrder.LayoutOrder; layout.Parent=frame
local title=Instance.new("TextLabel"); title.Size=UDim2.new(1,0,0,34); title.BackgroundTransparency=1; title.Text="LOCAL ROBLOX ASSISTANT"; title.TextColor3=Color3.fromRGB(235,241,255); title.TextXAlignment=Enum.TextXAlignment.Left; title.Font=Enum.Font.GothamBold; title.TextSize=16; title.LayoutOrder=1; title.Parent=frame
local subtitle=Instance.new("TextLabel"); subtitle.Size=UDim2.new(1,0,0,26); subtitle.BackgroundTransparency=1; subtitle.Text="Runs on your computer · Review code before using"; subtitle.TextColor3=Color3.fromRGB(154,168,190); subtitle.TextXAlignment=Enum.TextXAlignment.Left; subtitle.Font=Enum.Font.Gotham; subtitle.TextSize=12; subtitle.LayoutOrder=2; subtitle.Parent=frame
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
local status=Instance.new("TextLabel"); status.LayoutOrder=6; status.Size=UDim2.new(1,0,0,26); status.BackgroundTransparency=1; status.Text="Start the Local AI app or MCP server first."; status.TextColor3=Color3.fromRGB(164,181,206); status.TextXAlignment=Enum.TextXAlignment.Left; status.Font=Enum.Font.Gotham; status.TextSize=12; status.Parent=frame
local output=makeBox("Answer","Your answer will appear here.",225,7)
local row=Instance.new("Frame"); row.LayoutOrder=8; row.Size=UDim2.new(1,0,0,38); row.BackgroundTransparency=1; row.Parent=frame
local rowLayout=Instance.new("UIListLayout"); rowLayout.FillDirection=Enum.FillDirection.Horizontal; rowLayout.Padding=UDim.new(0,8); rowLayout.Parent=row
local function makeButton(text,color,width)
 local b=Instance.new("TextButton"); b.Size=UDim2.new(width,-4,1,0); b.BackgroundColor3=color; b.BorderSizePixel=0; b.Text=text; b.TextColor3=Color3.new(1,1,1); b.Font=Enum.Font.GothamSemibold; b.TextSize=12; b.Parent=row; return b
end
local ask=makeButton("Ask local AI",blue,0.5)
local insert=makeButton("Insert into selected script",Color3.fromRGB(51,111,85),0.5)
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
 local ok,response=pcall(function() return HttpService:RequestAsync({Url=URL,Method="POST",Headers={ ["Content-Type"]="application/json",["X-Bridge-Token"]=BRIDGE_TOKEN },Body=HttpService:JSONEncode({question=question.Text,context=suppliedContext})}) end)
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
