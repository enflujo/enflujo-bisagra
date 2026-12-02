-- Local model only: never opens or connects to Resolve.
local report=assert(io.open(arg[1],"w"))
local function mark(s) report:write(s.."\n");report:flush() end
local ok,err=pcall(function()
    for _,mode in ipairs({'constant','shared','variable','readback_failure'}) do
        local locked=false
        local undo=0
        local connection=true
        local deleted=false
        local selected=true
        local values={Angle=0,MotionBlur=1}
        local keys={}
        for frame=20,23 do keys[frame]={0} end
        if mode=='variable' then keys[22][1]=.2 end
        local spline={}
        local output={}
        function spline:GetKeyFrames() return keys end
        function spline:Delete() assert(not connection and mode~='shared');deleted=true end
        function output:GetTool() return spline end
        function output:GetConnectedInputs()
            if mode=='shared' then return {'another input'} end
            return connection and {'Angle'} or {}
        end
        local node={data={['bisagra.ImportID']=string.rep('a',64),['bisagra.ImportedFrames']=4}}
        node.Angle={GetExpression=function() return nil end,GetConnectedOutput=function() return connection and output or nil end,
            ConnectTo=function(_,value) connection=value~=nil end}
        node.MotionBlur={GetConnectedOutput=function() return nil end}
        function node:GetData(k) return self.data[k] end
        function node:SetData(k,v) self.data[k]=v end
        function node:SetInput(k,v) assert(k=='Angle' or k=='MotionBlur');values[k]=v end
        function node:GetInput(k,frame)
            assert(not locked,'Animated evaluation must happen unlocked')
            if k=='Angle' and connection then return keys[frame or 20][1] end
            if k=='Angle' and mode=='readback_failure' then return 1 end
            return values[k]
        end
        local c={}
        function c:IsLocked() return locked end
        function c:Lock() assert(not locked);locked=true end
        function c:Unlock() assert(locked);locked=false end
        function c:StartUndo() undo=undo+1 end
        function c:EndUndo() undo=undo-1 end
        function c:GetToolList(_,kind) assert(kind=='Transform');return {node} end
        function c:SetActiveTool() selected=false end
        local fn=assert(loadfile(@@SCRIPT@@));setfenv(fn,setmetatable({comp=c,print=function()end},{__index=getfenv(1)}))
        local loaded=pcall(fn)
        assert(not locked and undo==0)
        if mode=='constant' or mode=='shared' then
            assert(loaded and not connection and values.Angle==0 and values.MotionBlur==0 and not selected)
            assert(deleted==(mode=='constant'))
        else
            assert(not loaded and connection and values.MotionBlur==1 and not deleted)
        end
        mark(mode..'_OK')
    end
    mark('OPTIMIZE_OK')
end)
if not ok then mark('ERROR '..tostring(err)) end
report:close()
