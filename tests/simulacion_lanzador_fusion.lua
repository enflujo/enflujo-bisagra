-- UI event model only; no connection to a Resolve project.
local f=assert(io.open(@@REPORT@@,"w"))
local ok,err=pcall(function()
local items={};local queue={};local loaded=0;local count=128;local steps=0
local handlers=setmetatable({},{__index=function(t,k)local v={};rawset(t,k,v);return v end})
local window={On=handlers,GetItems=function()return items end,Show=function()end,Hide=function()end}
local ui={}
for _,name in ipairs({'VGroup','HGroup','Label','LineEdit','Button'}) do
 ui[name]=function(self,props)if props.ID then items[props.ID]=props end;return props end
end
function ui:QueueEvent(element,event,info)queue[#queue+1]=function()handlers[element.ID][event](info)end end
local dispatcher={AddWindow=function()return window end,ExitLoop=function()end}
function dispatcher:RunLoop()
 handlers.Start.Clicked({});assert(loaded==1 and #queue==1)
 table.remove(queue,1)();assert(count==256 and #queue==1)
 handlers.Pause.Clicked({});table.remove(queue,1)();assert(count==256 and #queue==0)
 handlers.Start.Clicked({});assert(loaded==1)
 while #queue>0 do table.remove(queue,1)() end
 assert(count==600 and steps==4 and items.Status.Text:find('COMPLETO'))
 handlers.bisagraImport.Close({})
end
local api={total=600,step=function()steps=steps+1;count=math.min(600,count+128);return count end}
local environment=setmetatable({fusion={UIManager=ui},bmd={UIDispatcher=function()return dispatcher end},dofile=function()loaded=loaded+1;return api end},{__index=getfenv(1)})
local chunk=assert(loadfile(@@LAUNCHER@@));setfenv(chunk,environment);chunk()
end)
f:write(ok and 'GRAPHICAL_IMPORT_OK' or tostring(err));f:close()
