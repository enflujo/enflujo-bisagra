-- PlanarTransform, inverse convention confirmed visually on the small probe.
local exportID="@@EXPORT_ID@@"
local nodeName="@@NODE_NAME@@"
local trackName="@@TRACK_NAME@@"
local total=@@TOTAL@@
local base=@@RAIZ@@
local reference=@@REFERENCE@@
local batchSize=128
local chunkChecksums=@@CHUNK_CHECKSUMS@@
local bootstrapChecksum=@@BOOTSTRAP_CHECKSUM@@
local origin=debug.getinfo(1,"S").source
assert(origin:sub(1,1)=="@","Run the Lua from its file using dofile")
local folder=assert(origin:sub(2):gsub("\\","/"):match("^(.*)/[^/]+$"),"Cannot locate import folder")
local logPath=folder.."/planar_import.log"
local function mark(message)
    local line=os.date("%Y-%m-%d %H:%M:%S").." bisagra Planar: "..message
    local file=assert(io.open(logPath,"a"));file:write(line.."\n");file:close();print(line)
end
local function readSetting(path,checksum)
    local file=assert(io.open(path,"rb"),"Missing import data: "..path)
    local text=file:read("*a");file:close()
    local a,b=1,0
    for i=1,#text do a=(a+text:byte(i))%65521;b=(b+a)%65521 end
    assert(a+b*65536==checksum,"Import data checksum differs: "..path)
    return assert(bmd.readstring(text),"Cannot parse native Matrix data: "..path)
end
local function transaction(name,action,keepUndo)
    assert(not c:IsLocked(),"Composition already locked")
    c:StartUndo(name);c:Lock()
    local ok,err=pcall(action)
    c:Unlock()
    -- Keep creation undo, but do not accumulate full-curve undo copies per batch.
    -- This discards only this import batch's undo event, never the user's stack.
    c:EndUndo(keepUndo==true)
    if not ok then mark("ERROR: "..tostring(err));error(err) end
end
local function components(value)
    local text=bmd.writestring({Value=value})
    assert(type(text)=="string","Cannot serialize native Track value")
    local body=text:match("ToRef%s*=%s*{(.-)}")
    assert(body,"Track value has no serializable ToRef Matrix; type="..type(value))
    body=body:gsub("%[%s*%d+%s*%]%s*=","")
    local result={}
    for token in body:gmatch("[^,]+") do
        local number=tonumber(token)
        assert(number,"Non-numeric ToRef component")
        result[#result+1]=number
    end
    assert(#result==16,"ToRef must contain exactly 16 components")
    return result
end
local api={tool=nil,spline=nil,busy=false,firstValue=nil,referenceValue=nil,total=total}
function api:initialize()
    if self.tool then return end
    local found=nil
    for _,tool in pairs(c:GetToolList(false,"Dimension.PlanarTransform")) do
        if tool:GetData("bisagra.PlanarImportID")==exportID then assert(not found,"Duplicate nodes for this exact export");found=tool end
    end
    local settings=readSetting(folder.."/inicio.setting",bootstrapChecksum)
    local seed=settings.Tools[trackName].KeyFrames[reference].Value
    self.referenceValue=seed
    if not found then
        assert(not c:FindTool(nodeName) and not c:FindTool(trackName),"A partial import without checkpoint exists; inspect it before retrying")
        transaction("Create bisagra PlanarTransform",function()
            c:SetActiveTool()
            mark("Creating one disconnected PlanarTransform and its Matrix track")
            c:Paste(settings)
            found=assert(c:FindTool(nodeName),"PlanarTransform was not created")
            found:SetAttrs({TOOLB_PassThrough=true})
            found:SetData("bisagra.PlanarImportID",exportID)
            found:SetData("bisagra.PlanarImportedFrames",0)
            found:SetData("bisagra.RunHash","@@RUN_HASH@@")
            found:SetData("bisagra.UncorrectedFrames",@@UNCORRECTED@@)
            c:SetActiveTool()
        end,true)
    end
    self.tool=found
    self.spline=assert(found.Track:GetConnectedOutput(),"Missing native Matrix track"):GetTool()
    self.firstValue=readSetting(folder.."/datos/000000.setting",chunkChecksums[1]).Keys[base].Value
end
function api:status()
    self:initialize()
    local count=self.tool:GetData("bisagra.PlanarImportedFrames")
    assert(type(count)=="number" and count==math.floor(count) and count>=0 and count<=total,"Invalid planar checkpoint")
    mark(count.."/"..total.." imported")
    return count
end
function api:storedKeys()
    assert(not c:IsLocked(),"Do not read native settings while editing under lock")
    -- GetInput(Track,time) is an evaluated userdata in Resolve, not a saved Matrix.
    -- Read the spline once per block, never serialize the whole curve per frame.
    local ok,keys=pcall(function() return self.spline:GetKeyFrames() end)
    local function usable(value)
        if type(value)~="table" then return false end
        for frame,key in pairs(value) do
            if type(frame)=="number" then
                if type(key)~="table" or key.Value==nil then return false end
                return pcall(components,key.Value)
            end
        end
        return false
    end
    if ok and usable(keys) then return keys end
    mark("Reading saved Matrix spline settings (evaluated Track userdata is not used)")
    local saved=self.spline:SaveSettings()
    -- Round-trip native settings so Value is reconstructed from its Matrix constructor.
    local text=assert(bmd.writestring(saved),"Cannot serialize saved Matrix spline")
    assert(text:find("ToRef%s*="),"Saved spline contains no ToRef matrices")
    local parsed=assert(bmd.readstring(text),"Cannot parse saved Matrix spline")
    local tools=assert(parsed.Tools,"Saved spline has no Tools")
    local entry=tools[trackName]
    if not entry then
        for _,candidate in pairs(tools) do
            if type(candidate)=="table" and candidate.KeyFrames then
                assert(not entry,"Ambiguous saved Matrix spline");entry=candidate
            end
        end
    end
    keys=assert(entry and entry.KeyFrames,"Saved spline has no Matrix keys")
    assert(usable(keys),"Saved Matrix keys cannot be verified")
    return keys
end
function api:verify(frame,wanted,stored)
    assert(not c:IsLocked(),"Do not evaluate native matrices while editing under lock")
    local key=assert(stored[frame],"Missing stored Matrix key at "..frame)
    local actual=components(key.Value);local expected=components(wanted)
    local maximum=0
    for i=1,16 do maximum=math.max(maximum,math.abs(actual[i]-expected[i])) end
    mark("READBACK Matrix at "..frame..": max component difference="..string.format("%.12g",maximum))
    assert(maximum<=0.000001,"Native Matrix readback differs at "..frame)
end
function api:step()
    assert(not self.busy,"Planar import already running")
    self:initialize();c:SetActiveTool()
    local count=self:status()
    if count==total then mark("Already COMPLETE; no data changed");return count end
    self.busy=true
    local finish=math.min(total,count+batchSize)
    local block=math.floor(count/batchSize)
    local ok,err=pcall(function()
        mark("Reading Matrix block "..block..", source frames "..(base+count)..".."..(base+finish-1))
        local data=readSetting(folder.."/datos/"..string.format("%06d.setting",block),assert(chunkChecksums[block+1],"Missing block checksum"))
        assert(data.ExportID==exportID and data.First==base+count and data.Count==finish-count,"Matrix block belongs to a different export/range")
        local keys={};local keyCount=0
        for frame,key in pairs(data.Keys) do
            if type(frame)=="number" then
                assert(frame==math.floor(frame) and frame>=base+count and frame<base+finish,"Unexpected key frame")
                keys[frame]=key;keyCount=keyCount+1
            end
        end
        assert(keyCount==finish-count,"Incomplete Matrix block")
        transaction("Load bisagra Matrix block",function()
            mark("BEGIN Matrix SetKeyFrames "..(base+count)..".."..(base+finish-1))
            self.spline:SetKeyFrames(keys,false)
            mark("END Matrix SetKeyFrames")
        end,false)
        local stored=self:storedKeys()
        self:verify(base+count,keys[base+count].Value,stored)
        self:verify(base+finish-1,keys[base+finish-1].Value,stored)
        self:verify(base,self.firstValue,stored)
        self:verify(reference,self.referenceValue,stored)
        if finish==total then
            mark("Checking native key-time count, without copying all Matrix values")
            local times=self.tool.Track:GetKeyFrames();local number=0
            assert(type(times)=="table","Cannot read native key times")
            for key in pairs(times) do if type(key)=="number" then number=number+1 end end
            assert(number==total,"Native key count differs: "..number.." expected "..total)
        end
        transaction("Confirm bisagra Matrix checkpoint",function()
            if finish==total then self.tool:SetAttrs({TOOLB_PassThrough=false}) end
            self.tool:SetData("bisagra.PlanarImportedFrames",finish)
        end,false)
    end)
    self.busy=false
    if not ok then error(err) end
    mark(finish.."/"..total..(finish==total and " COMPLETE. Connect this PlanarTransform instead of the old stabilization node." or " saved. Continue with fp:run()"))
    return finish
end
function api:run()
    local started=os.time();local count=0
    for block=1,8 do
        count=self:step()
        if count==total or os.time()-started>=5 then break end
    end
    return count
end
mark("Full inverse-convention planar import; batches do not retain per-batch undo snapshots")
local ok,err=pcall(function() api:step() end)
if not ok then api.lastError=tostring(err);mark("IMPORT STOPPED, NOT COMPLETE: "..api.lastError) end
return api
