-- Only a host model. Never connects to Resolve or Fusion.
print=function() end
local report=assert(io.open(arg[1],"w"))
local function stage(text) report:write(text.."\n");report:flush() end
stage('START')
local testOK,testError=pcall(function()
local total=@@TOTAL@@
local nodes={}
local locked=false
local undo=0
local failY=false
local badReadback=false
local maxKeys=0
local function link(tool) return {GetConnectedOutput=function() return {GetTool=function() return tool end} end} end
local function tool(kind)
    local t={kind=kind,data={},curves={},attrs={}}
    function t:SetAttrs(attrs) for k,v in pairs(attrs) do self.attrs[k]=v end end
    function t:GetAttrs() return self.attrs end
    function t:SetData(k,v) self.data[k]=v end
    function t:GetData(k) return self.data[k] end
    function t:SetInput(k,v) self[k]=v end
    function t:Delete() for i,v in ipairs(nodes) do if v==self then table.remove(nodes,i);break end end end
    function t:AddModifier(input,reg)
        if reg=="XYPath" then self.Center=link(tool("XYPath"));return true end
        local spline={keys={}}
        function spline:SetKeyFrames(keys,replace)
            assert(not replace,"Must merge bounded blocks")
            local size=0
            for _ in pairs(keys) do size=size+1 end
            assert(size<=128,"Unbounded key request");maxKeys=math.max(maxKeys,size)
            if failY and input=="Y" then failY=false;error("Injected native Y failure") end
            for frame,key in pairs(keys) do self.keys[frame]=key end
        end
        self.curves[input]=spline;self[input]=link(spline);return true
    end
    function t:GetInput(input,frame)
        assert(not locked,"Input evaluation while locked can be stale")
        if badReadback and input=="Y" and frame==384 then return .123 end
        if not self.curves[input] then return self[input] end
        return self.curves[input].keys[frame] and self.curves[input].keys[frame][1]
    end
    return t
end
local media=tool("MediaIn")
media.attrs={TOOLS_Clip_Path=@@SOURCE@@.."/00000.dng",TOOLI_Clip_Width=4056,TOOLI_Clip_Height=3040,TOOLI_Clip_Aspect=1,TOOLI_Clip_TrimIn=0,TOOLN_Clip_Start=0,TOOLI_Clip_Length=total}
c={}
setmetatable(c,{__newindex=function(_,k,v) assert(k~="CurrentTime","Must not seek during import");rawset(c,k,v) end})
function c:GetToolList(selected,kind) if kind=="MediaIn" then return {media} end;return nodes end
function c:GetPrefs(key) return ({['Comp.FrameFormat.Width']=4056,['Comp.FrameFormat.Height']=3040,['Comp.FrameFormat.Rate']=24})[key] end
function c:IsLocked() return locked end
function c:Lock() assert(not locked);locked=true end
function c:Unlock() assert(locked);locked=false end
function c:StartUndo() undo=undo+1 end
function c:EndUndo() undo=undo-1;assert(undo>=0) end
function c:AddTool(kind) local t=tool(kind);nodes[#nodes+1]=t;return t end
function c:SetActiveTool() end
local function runExport()
    local fn=assert(loadfile(@@SCRIPT@@))
    setfenv(fn,setmetatable({comp=c,print=function() end},{__index=getfenv(1)}))
    return fn()
end
local api=runExport()
stage('FIRST_BLOCK')
assert(api:status()==128 and #nodes==1)
assert(api.tool.attrs.TOOLB_PassThrough==true)
failY=true
local ok,err=pcall(function() api:step() end)
assert(not ok and tostring(err):match("Injected native Y failure"))
stage('EXPECTED_ERROR')
assert(not locked and undo==0 and not api.busy)
assert(api:status()==128,"Partial block must not advance checkpoint")
api=runExport()
stage('RESUMED')
assert(#nodes==1 and api:status()==256,"Resume must reuse node and overwrite the partial block")
assert(api:step()==384)
badReadback=true
local readOK,readError=pcall(function() api:step() end)
assert(not readOK and tostring(readError):match("expected=") and tostring(readError):match("actual="))
assert(api:status()==384 and not locked and undo==0 and not api.busy)
assert(api.tool.attrs.TOOLB_PassThrough==true)
api:inspect(384)
badReadback=false
assert(api:step()==512,"A failed verification must retry the same block")
stage('READBACK_FAILURE_RETRY_OK')
while api:status()<total do api:run() end
stage('COMPLETE')
assert(api.tool.attrs.TOOLB_PassThrough==false)
local xy=api.tool.Center:GetConnectedOutput():GetTool()
for _,info in ipairs({{xy,'X'},{xy,'Y'},{api.tool,'Angle'}}) do
    if not info[1].curves[info[2]] then
        assert(info[2]=='Angle' and info[1]:GetInput('Angle',0)==0)
    else
    local keys=info[1].curves[info[2]].keys
    local count=0
    for frame,key in pairs(keys) do
        count=count+1
        local wanted=info[2]=='X' and .5+frame/4056 or (info[2]=='Y' and .5+frame/3040 or 0)
        assert(math.abs(key[1]-wanted)<0.000000000001,"Wrong frame/value mapping")
    end
    assert(count==total,"Missing or duplicate frame keys")
    end
end
assert(api.tool:GetInput('MotionBlur')==0)
assert(api:step()==total and #nodes==1 and not locked and undo==0)
assert(maxKeys==128)
stage('BOUNDED_RESUME_OK '..total)
end)
if not testOK then stage('ERROR: '..tostring(testError)) end
report:close()
