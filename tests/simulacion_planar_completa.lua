-- Model host using real Matrix values parsed by Blackmagic, no Resolve connection.
local log=assert(io.open(arg[1],"w"))
local function mark(s) log:write(s.."\n");log:flush() end
local ok,err=pcall(function()
local folder=@@FOLDER@@
local nodeName=@@NODE@@
local trackName=@@TRACK@@
local total=@@TOTAL@@
local savedFallback=@@SAVED_FALLBACK@@
local nodes={};local node=nil;local locked=false;local undo=0;local keptUndo=0
local failNext=false;local badReadback=false;local maxKeys=0
local incorrect=bmd.readstring('{Value=Matrix{RefTime=0,RefSize={4056,3040},RefAspect={1,1},ToRef={[0]=1,0,0,0,0,1,0,0,0,0,1,0,0.333,0,0,1}}}').Value
local function create(settings)
 local original=settings.Tools[trackName].KeyFrames
 local spline={keys={}}
 for f,k in pairs(original) do if type(f)=='number' then spline.keys[f]=k end end
 function spline:SetKeyFrames(keys,replace)
  assert(locked and not replace);local n=0
  for f,key in pairs(keys) do
   self.keys[f]=key;n=n+1
   if failNext and n==32 then failNext=false;error('Injected partial native write') end
  end
  assert(n<=128);maxKeys=math.max(n,maxKeys)
 end
 function spline:GetKeyFrames()
  -- Exercise saved-settings fallback: some native key APIs omit typed Values.
  local t={};for f,k in pairs(self.keys) do t[f]=savedFallback and {k[1]} or k end
  if not savedFallback and badReadback and t[384] then t[384]={384,Value=incorrect} end
  return t
 end
 function spline:SaveSettings()
  local keys={};for f,k in pairs(self.keys) do keys[f]=k end
  if badReadback and keys[384] then
   keys[384]={384,Value=incorrect}
  end
  return {Tools={[trackName]={KeyFrames=keys}}}
 end
 node={data={},attrs={}}
 function node:GetData(k) return self.data[k] end
 function node:SetData(k,v) self.data[k]=v end
 function node:SetAttrs(a) for k,v in pairs(a) do self.attrs[k]=v end end
 function node:GetInput(input,f)
  error('Evaluated Track is opaque userdata: importer must read saved spline instead')
 end
 node.Track={GetConnectedOutput=function()return{GetTool=function()return spline end}end,
  GetKeyFrames=function()local t={}for f in pairs(spline.keys)do t[f]=true end return t end}
 node.spline=spline;nodes[1]=node
end
local c={}
function c:IsLocked()return locked end
function c:Lock()assert(not locked);locked=true end
function c:Unlock()assert(locked);locked=false end
function c:StartUndo()undo=undo+1 end
function c:EndUndo(keep)undo=undo-1;if keep then keptUndo=keptUndo+1 end end
function c:SetActiveTool()end
function c:GetPrefs(k)return({['Comp.FrameFormat.Width']=4056,['Comp.FrameFormat.Height']=3040,['Comp.FrameFormat.Rate']=24})[k]end
function c:FindTool(name)if name==nodeName then return node end;if name==trackName and node then return node.spline end end
function c:Paste(settings)assert(not node);create(settings)end
function c:GetToolList(selected,kind)
 if kind=='MediaIn' then return {{GetAttrs=function()return{TOOLS_Clip_Path=@@SOURCE@@..'/00000.dng',TOOLI_Clip_Width=4056,TOOLI_Clip_Height=3040,TOOLI_Clip_Aspect=1,TOOLI_Clip_Length=total,TOOLI_Clip_TrimIn=0,TOOLN_Clip_Start=0}end}}end
 return nodes
end
local function loadImporter()
 local fn=assert(loadfile(folder..'/cargar_planar_completa.lua'))
 setfenv(fn,setmetatable({comp=c,print=function()end},{__index=getfenv(1)}));return fn()
end
local api=loadImporter();assert(not api.lastError);assert(api:status()==128)
failNext=true
local worked=pcall(function()api:step()end)
assert(not worked and api:status()==128 and not locked and undo==0 and not api.busy)
api=loadImporter();assert(not api.lastError and #nodes==1 and api:status()==256)
local path=folder..'/datos/000002.setting'
local file=assert(io.open(path,'rb'));local text=file:read('*a');file:close()
file=assert(io.open(path,'wb'));file:write(text..' ');file:close()
worked=pcall(function()api:step()end)
assert(not worked and api:status()==256 and not locked)
file=assert(io.open(path,'wb'));file:write(text);file:close()
assert(api:step()==384)
badReadback=true
worked=pcall(function()api:step()end)
assert(not worked and api:status()==384 and not locked and not api.busy)
badReadback=false
assert(api:step()==512)
while api:status()<total do api:run() end
local count=0;for f in pairs(node.spline.keys)do assert(f>=0 and f<total);count=count+1 end
assert(count==total and node.attrs.TOOLB_PassThrough==false and #nodes==1)
assert(not locked and undo==0 and keptUndo==1 and maxKeys==128)
mark('PLANAR_FULL_OK '..total)
end)
if not ok then mark('ERROR '..tostring(err)) end
log:close()
