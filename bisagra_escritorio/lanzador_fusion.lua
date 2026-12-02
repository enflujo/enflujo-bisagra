-- bisagra: one menu action, automatic bounded import with pause/resume.
local host=fusion or fu
assert(host and host.UIManager,"bisagra: esta edición no ofrece UIManager para abrir el importador gráfico. Consulta la compatibilidad de scripting de tu edición de Resolve.")
local initialPath=@@LOADER@@
if initialPath~="" and not initialPath:find("[/\\]") then
 local origin=debug.getinfo(1,"S").source
 local directory=origin:sub(2):gsub("\\","/"):match("^(.*)/[^/]+$")
 if directory then initialPath=directory.."/"..initialPath end
end
local ui=host.UIManager
local disp=bmd.UIDispatcher(ui)
local win=disp:AddWindow({ID="bisagraImport",WindowTitle="bisagra · Importar seguimiento",Geometry={250,200,650,210}},ui:VGroup{
 ui:Label{Text="Elige cargar_planar_completa.lua o cargar_transform.lua dentro del paquete exportado.",WordWrap=true},
 ui:HGroup{ui:LineEdit{ID="Path",Text=initialPath},ui:Button{ID="Browse",Text="Elegir…"}},
 ui:Label{ID="Status",Text="Abre la secuencia original en la página Fusion, sin cambios de velocidad. El nodo se creará desconectado.",WordWrap=true},
 ui:HGroup{ui:Button{ID="Start",Text="Importar / reanudar"},ui:Button{ID="Pause",Text="Pausar",Enabled=false},ui:Button{ID="Pump",Hidden=true}}
})
local items=win:GetItems()
local api=nil;local active=false;local pending=false;local loadedPath=nil
local function stop(message)
 active=false;items.Pause.Enabled=false;items.Start.Enabled=true;items.Path.Enabled=true;items.Browse.Enabled=true
 items.Status.Text=message
end
local function queue()
 if not pending then pending=true;ui:QueueEvent(items.Pump,"Clicked",{}) end
end
function win.On.Pump.Clicked(ev)
 pending=false;if not active then return end
 local ok,count=pcall(function()return api:step()end)
 if not ok then stop("Importación detenida: "..tostring(count));return end
 items.Status.Text=tostring(count).." / "..tostring(api.total).." fotogramas importados"
 if count>=api.total then stop("COMPLETO: "..count.." cuadros. Conecta el nuevo nodo entre MediaIn y MediaOut.") else queue() end
end
function win.On.Start.Clicked(ev)
 if active then return end
 local path=items.Path.Text
 if not path or path:match("^%s*$") then stop("Pulsa «Elegir…» y selecciona el archivo de carga dentro del paquete exportado.");return end
 local filename=path:gsub("\\","/"):match("[^/]+$")
 if filename=="bisagra Importar.lua" then stop("Elige cargar_planar_completa.lua o cargar_transform.lua, no el archivo que abre esta ventana.");return end
 local ok,err=pcall(function()
  if not api or path~=loadedPath then api=dofile(path);loadedPath=path end
  assert(type(api)=="table" and type(api.step)=="function" and type(api.total)=="number","Este paquete no admite importación gráfica. Expórtalo con bisagra actualizado.")
  if api.lastError then error(api.lastError) end
 end)
 if not ok then api=nil;stop("No se pudo iniciar: "..tostring(err));return end
 active=true;items.Start.Enabled=false;items.Pause.Enabled=true;items.Path.Enabled=false;items.Browse.Enabled=false;queue()
end
function win.On.Pause.Clicked(ev) stop("Pausado. «Importar / reanudar» continúa desde el último bloque confirmado.") end
function win.On.Browse.Clicked(ev)
 local path=host:RequestFile();if path then items.Path.Text=path end
end
function win.On.bisagraImport.Close(ev) active=false;disp:ExitLoop() end
win:Show();disp:RunLoop();active=false;win:Hide()
