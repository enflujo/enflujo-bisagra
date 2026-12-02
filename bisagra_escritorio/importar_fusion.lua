-- Resumable integer-frame import. This template is filled by resolve_bridge.py.
local importID="@@IMPORT_ID@@"
local total=@@TOTAL@@
local base=@@RAIZ@@
local constantAngle=@@CONSTANT_ANGLE@@
local batchSize=128
local logPath=@@LOG_PATH@@
local nodeName=@@NODE_NAME@@
local function mark(message)
    local line=os.date("%Y-%m-%d %H:%M:%S").." bisagra: "..message
    local file=assert(io.open(logPath,"a"),"Cannot write import log: "..logPath)
    file:write(line.."\n");file:close()
    print(line)
end
local api={tool=nil,channels=nil,busy=false,total=total}
local function transaction(name,action)
    assert(not c:IsLocked(),"Composition is already locked; this importer did not lock it")
    local undo=false
    local locked=false
    local ok,err=pcall(function()
        c:StartUndo(name);undo=true
        c:Lock();locked=true
        action()
    end)
    -- Never seek CurrentTime while locked, never render or attach source media.
    if locked then mark("Releasing composition lock");c:Unlock();mark("Composition released") end
    if undo then c:EndUndo(ok) end
    if not ok then mark("ERROR: "..tostring(err));error(err) end
end
local function attach(tool,input)
    local output=tool[input]:GetConnectedOutput()
    assert(output,"Missing animation for "..input)
    return {tool=tool,input=input,spline=output:GetTool()}
end
function api:initialize()
    if self.tool then return end
    mark("Looking for this exact export")
    local found=nil
    for _,tool in pairs(c:GetToolList(false,"Transform")) do
        if tool:GetData("bisagra.ImportID")==importID then
            assert(not found,"Multiple nodes for this export; choose one before continuing")
            found=tool
        end
    end
    if not found then
        transaction("Create bisagra import node",function()
            mark("Creating disconnected Transform")
            c:SetActiveTool()
            found=assert(c:AddTool("Transform",false,2,3),"Transform unavailable")
            local ok,err=pcall(function()
                found:SetAttrs({TOOLS_Name=nodeName,TOOLB_PassThrough=true})
                found.Pivot={0.5,0.5};found.Size=1
                found:SetInput("MotionBlur",0)
                mark("Creating empty XYPath")
                assert(found:AddModifier("Center","XYPath"),"XYPath unavailable")
                local xy=found.Center:GetConnectedOutput():GetTool()
                mark("Creating empty X spline");assert(xy:AddModifier("X","BezierSpline"),"X spline unavailable")
                mark("Creating empty Y spline");assert(xy:AddModifier("Y","BezierSpline"),"Y spline unavailable")
                if constantAngle==nil then
                    mark("Creating empty Angle spline");assert(found:AddModifier("Angle","BezierSpline"),"Angle spline unavailable")
                else
                    found:SetInput("Angle",constantAngle)
                    mark("Angle is constant; no Angle spline or per-frame Angle keys")
                end
                found:SetData("bisagra.ImportID",importID)
                found:SetData("bisagra.ImportedFrames",0)
                found:SetData("bisagra.RunHash","@@RUN_HASH@@")
                found:SetData("bisagra.UncorrectedFrames",@@UNCORRECTED@@)
            end)
            if not ok then found:Delete();found=nil;error(err) end
        end)
    end
    local xy=found.Center:GetConnectedOutput():GetTool()
    self.channels={attach(xy,"X"),attach(xy,"Y")}
    if constantAngle==nil then self.channels[3]=attach(found,"Angle") end
    self.tool=found
end
function api:status()
    self:initialize()
    local count=self.tool:GetData("bisagra.ImportedFrames")
    assert(type(count)=="number" and count>=0 and count<=total and count==math.floor(count),"Invalid import checkpoint")
    mark(tostring(count).."/"..total.." frames imported; source indices "..base..".."..(base+total-1))
    return count
end
local function verify(info,frame,values)
    local actual=info.tool:GetInput(info.input,frame)
    local wanted=assert(values[frame],"Missing exported sample "..frame)[1]
    local text=type(actual)=="number" and string.format("%.17g",actual) or tostring(actual)
    local delta=type(actual)=="number" and string.format("%.17g",actual-wanted) or "unavailable"
    local message=info.input.." at "..frame..": expected="..string.format("%.17g",wanted)..", actual="..text..", type="..type(actual)..", delta="..delta
    mark("READBACK "..message)
    assert(type(actual)=="number" and math.abs(actual-wanted)<=0.000001*math.max(1,math.abs(wanted)),"Key readback differs for "..message)
end
function api:inspect(frame)
    self:initialize()
    assert(not c:IsLocked(),"Unlock is required before evaluating curves; importer will not unlock a foreign lock")
    local count=self.tool:GetData("bisagra.ImportedFrames")
    frame=frame or base+count
    assert(type(frame)=="number" and frame>=base and frame<base+total,"Frame outside this export")
    local values={keysX,keysY,keysAngle}
    for i,info in ipairs(self.channels) do
        local ok,err=pcall(function() verify(info,frame,values[i]) end)
        if not ok then mark("INSPECT mismatch: "..tostring(err)) end
    end
    return count
end
function api:step()
    assert(not self.busy,"Import already running")
    self:initialize()
    c:SetActiveTool()
    local count=self.tool:GetData("bisagra.ImportedFrames")
    assert(type(count)=="number" and count>=0 and count<=total and count==math.floor(count),"Invalid import checkpoint")
    if count==total then mark("Already complete; no keys added");return count end
    self.busy=true
    local finish=math.min(total,count+batchSize)
    local values={keysX,keysY,keysAngle}
    local ok,err=pcall(function()
        transaction("bisagra frames "..(base+count)..".."..(base+finish-1),function()
            for channel,info in ipairs(self.channels) do
                local keys={}
                for i=count,finish-1 do
                    local frame=base+i
                    keys[frame]=assert(values[channel][frame],"Missing exported key "..frame)
                end
                mark("BEGIN "..info.input.." keys "..(base+count)..".."..(base+finish-1))
                -- Merge this bounded block. Retrying a partial block overwrites
                -- the same indices, without deleting previously committed keys.
                info.spline:SetKeyFrames(keys,false)
                mark("END "..info.input)
            end
        end)
        -- GetInput evaluates animated inputs. Evaluate only after all channel
        -- edits have released the composition lock, not during a partial update.
        assert(not c:IsLocked(),"Cannot verify while composition is locked")
        for channel,info in ipairs(self.channels) do
            mark("VERIFY unlocked "..info.input)
            local frames={[base]=true,[base+count]=true,[base+finish-1]=true}
            if count>0 then frames[base+count-1]=true end
            for frame in pairs(frames) do verify(info,frame,values[channel]) end
            mark("VERIFIED "..info.input)
        end
        if constantAngle~=nil then
            for _,frame in ipairs({base,base+finish-1}) do
                local actual=self.tool:GetInput("Angle",frame)
                assert(type(actual)=="number" and math.abs(actual-constantAngle)<0.000001,"Constant angle differs at "..frame)
            end
        end
        transaction("Confirm bisagra import checkpoint",function()
            if finish==total then
                mark("All keys loaded; enabling Transform")
                self.tool:SetAttrs({TOOLB_PassThrough=false})
            end
            self.tool:SetData("bisagra.ImportedFrames",finish)
        end)
    end)
    self.busy=false
    if not ok then error(err) end
    mark(tostring(finish).."/"..total..(finish==total and " COMPLETE. Connect this node manually, replacing the old test/import node." or " saved. Continue with bisagra:run() (bisagra = dofile of this script)."))
    return finish
end
function api:run()
    -- Return control regularly instead of a single unbounded full-reel call.
    local start=os.time()
    local count=0
    for block=1,8 do
        count=self:step()
        if count==total or os.time()-start>=5 then break end
    end
    if count<total then mark("Returned control to Resolve. Repeat bisagra:run() to continue, or bisagra:step() for only 128 frames.") end
    return count
end
bisagraImporter=api
mark("Starting bounded import; log: "..logPath)
local loaded,loadError=pcall(function() api:step() end)
if not loaded then
    api.lastError=tostring(loadError)
    mark("IMPORT STOPPED, NOT COMPLETE: "..api.lastError..". Controller returned for bisagra:inspect(frame); checkpoint was not advanced.")
end
return api
