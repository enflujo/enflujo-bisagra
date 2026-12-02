-- Optimize only the exact, complete bisagra import identified below.
-- X/Y, source connections, image filter and original files are never modified.
local c=comp or (fusion and fusion:GetCurrentComp())
assert(c,"Open the composition containing the complete bisagra import")
local importID="@@IMPORT_ID@@"
local total=@@TOTAL@@
local base=@@RAIZ@@
local constant=@@CONSTANT_ANGLE@@
local function mark(text)
    local line=os.date("%Y-%m-%d %H:%M:%S").." bisagra optimize: "..text
    local file=assert(io.open(@@LOG_PATH@@,"a"));file:write(line.."\n");file:close();print(line)
end
mark("Finding exact complete import; no new nodes or tracking")
assert(not c:IsLocked(),"Composition already locked; optimizer did not lock it")
local xf=nil
for _,tool in pairs(c:GetToolList(false,"Transform")) do
    if tool:GetData("bisagra.ImportID")==importID then
        assert(not xf,"Multiple nodes for this import; optimizer will not choose arbitrarily")
        xf=tool
    end
end
assert(xf,"No node for this exact export. Open its Fusion composition first")
assert(xf:GetData("bisagra.ImportedFrames")==total,"Import is incomplete; finish it before optimizing")
local expression=xf.Angle:GetExpression()
assert(not expression or expression=="","Angle has a custom expression; it will not be replaced")
local output=xf.Angle:GetConnectedOutput()
local spline=output and output:GetTool()
if spline then
    mark("Reading only the Angle spline once to prove it is constant")
    local keys=spline:GetKeyFrames()
    local count=0
    for frame,key in pairs(keys) do
        assert(type(frame)=="number" and frame>=base and frame<base+total and frame==math.floor(frame),"Angle has extra/non-integer keys; preserving it")
        assert(type(key[1])=="number" and key[1]==constant,"Angle is not constant; preserving rotation")
        count=count+1
    end
    assert(count==total,"Unexpected Angle key count; preserving the curve")
    mark("Verified "..count.." identical Angle keys; replacing with constant "..constant)
else
    assert(xf:GetInput("Angle",base)==constant,"Static Angle differs from the export")
    mark("Angle already constant")
end
local previousBlur=xf:GetInput("MotionBlur")
assert(type(previousBlur)=="number","Cannot read MotionBlur")
assert(not xf.MotionBlur:GetConnectedOutput(),"Animated MotionBlur will not be overwritten")
c:StartUndo("Optimize bisagra constant rotation")
c:Lock()
local ok,err=pcall(function()
    if output then xf.Angle:ConnectTo() end
    assert(not xf.Angle:GetConnectedOutput(),"Angle spline did not disconnect")
    xf:SetInput("Angle",constant)
    xf:SetInput("MotionBlur",0)
end)
c:Unlock()
if ok then
    ok,err=pcall(function()
        assert(not xf.Angle:GetConnectedOutput(),"Angle is still animated")
        for _,frame in ipairs({base,base+math.floor(total/2),base+total-1}) do
            assert(xf:GetInput("Angle",frame)==constant,"Constant Angle readback differs")
        end
        assert(xf:GetInput("MotionBlur")==0,"MotionBlur did not disable")
    end)
end
if not ok then
    -- Reattach the original curve on failure. Nothing was deleted yet.
    c:Lock()
    if output then xf.Angle:ConnectTo(output) end
    xf:SetInput("MotionBlur",previousBlur)
    c:Unlock();c:EndUndo(false)
    mark("ERROR; original animation restored: "..tostring(err));error(err)
end
-- Delete only a now-unreferenced modifier. A shared modifier remains intact.
if spline then
    local checked,links=pcall(function() return output:GetConnectedInputs() end)
    if checked and type(links)=="table" and not next(links) then
        mark("Deleting unused constant Angle modifier")
        local deleted,deleteError=pcall(function() spline:Delete() end)
        if not deleted then mark("Detached modifier retained: "..tostring(deleteError)) end
    else mark("Detached Angle modifier retained because it is shared or connections could not be checked") end
end
xf:SetData("bisagra.ConstantAngleOptimization",1)
c:EndUndo(true)
pcall(function() c:SetActiveTool() end)
mark("COMPLETE: Angle static, MotionBlur=0. X/Y and image filter unchanged. No pixel processing or new import was performed.")
print("bisagra: close Spline/Keyframes panels and turn off viewer Show Controls to compare interaction and playback. Undo is available; no undo history was cleared.")
