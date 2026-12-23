import React, { act } from 'react'
import {createRoot, type Root} from 'react-dom/client'
import {afterEach, beforeEach, expect, it, vi} from 'vitest'
import DashboardPage from '../../../gui/src/modules/DashboardPage'
import DashboardTab from '../../../gui/src/modules/editor/tabs/DashboardTab'
import type {PageConfig} from '../../../gui/src/lib/api'

const {get,post,list}=vi.hoisted(()=>({get:vi.fn(),post:vi.fn(),list:vi.fn()}))
vi.mock('../../../gui/src/lib/http',()=>({http:{get,post}}))
vi.mock('../../../gui/src/lib/api',()=>({listFoldersWithPages:list}))
;(globalThis as any).IS_REACT_ACT_ENVIRONMENT=true
let root:Root, host:HTMLDivElement, cfg:PageConfig
const data={title:'Outstanding',widget:{kind:'kpi',critical:10,link:'order_headers'},columns:['label','value','target'],rows:[{label:'Today',value:42,target:100}]}
beforeEach(()=>{
 vi.clearAllMocks()
 host=document.createElement('div')
 document.body.appendChild(host)
 root=createRoot(host)
 cfg={page:{id:1,folder_id:1,name:'control',alias:'Control',type:'dashboard'},version:{id:1,version:'v1'},config:{parameters:{client_id:{type:'string'}},dashboard:{widgets:[{page:'orders',width:4},{page:'blocked',width:4}]}}}
 get.mockResolvedValue({widgets:{orders:data,blocked:{error:'Unavailable widget'}}})
})
afterEach(()=>{act(()=>root.unmount());host.remove();vi.useRealTimers()})
async function render(preview=false){
 await act(async()=>root.render(<DashboardPage pageConfig={cfg} urlParams={new URLSearchParams('client_id=A%26B')} preview={preview}/>))
}
it('loads once, forwards filters, links and isolates unavailable widgets',async()=>{
 await render()
 expect(get).toHaveBeenCalledTimes(1)
 expect(get.mock.calls[0][0]).toBe('/gui/page/control/widgets?client_id=A%26B')
 expect(host.textContent).toContain('42')
 expect(host.querySelector('a')?.getAttribute('href')).toBe('#/pages/order_headers?client_id=A%26B')
 expect(host.textContent).toContain('Unavailable widget')
 await act(async()=>host.querySelector('button')!.click())
 expect(get).toHaveBeenCalledTimes(2)
})
it.each(['bar','donut','line','progress','table'])('renders standalone %s preview using unsaved data',async kind=>{
 cfg.page.type='widget'
 cfg.config={widget:{kind,sql:'SELECT 1'}}
 post.mockResolvedValue({widgets:{control:{...data,widget:{kind}}}})
 await render(true)
 expect(post.mock.calls[0][1]).toEqual(cfg.config)
 expect(get).not.toHaveBeenCalled()
 expect(host.textContent).toContain('42')
})
it('refreshes automatically and stops when unmounted',async()=>{
 vi.useFakeTimers()
 cfg.config.dashboard.refresh=15
 await render()
 await act(async()=>vi.advanceTimersByTimeAsync(15000))
 expect(get).toHaveBeenCalledTimes(2)
 await act(async()=>root.render(null))
 await vi.advanceTimersByTimeAsync(15000)
 expect(get).toHaveBeenCalledTimes(2)
})
it('adds only an active widget reference, without copying SQL into the dashboard',async()=>{
 list.mockResolvedValue({folders:[{pages:[{id:2,type:'widget',name:'late',alias:'Late',active:true},{id:3,type:'dashboard',name:'other',alias:'Other',active:true}]}]})
 const update=(f:(c:any)=>void)=>f(cfg.config)
 cfg.config.dashboard.widgets=[]
 await act(async()=>root.render(<DashboardTab working={cfg} update={update}/>))
 const select=host.querySelectorAll('select')[0]
 expect(select.options).toHaveLength(2)
 await act(async()=>{select.value='late';select.dispatchEvent(new Event('change',{bubbles:true}))})
 await act(async()=>host.querySelector('button')!.click())
 expect(cfg.config.dashboard.widgets).toEqual([{page:'late',width:6,height:2}])
})
it('exposes shared widget editing only in design mode',async()=>{
 await render()
 expect(host.querySelector('[aria-label="Configure widget orders"]')).toBeNull()
 await act(async()=>root.render(<DashboardPage designMode pageConfig={cfg} urlParams={new URLSearchParams()}/>))
 expect(host.querySelector('[aria-label="Configure widget orders"]')).toBeTruthy()
})

it('shows a labelled parameter as a filter that applies at once, and keeps the form for the rest',async()=>{
 const onParamsChange=vi.fn()
 cfg.config.parameters={client_id:{type:'string'},day:{type:'date',label:'Planning date',default:'2026-12-22'}}
 await act(async()=>root.render(<DashboardPage pageConfig={cfg} urlParams={new URLSearchParams('client_id=A&other=1')} onParamsChange={onParamsChange}/>))
 expect(get.mock.calls[0][0]).toContain('day=2026-12-22')
 expect(host.querySelectorAll('form input')).toHaveLength(1)
 await act(async()=>host.querySelector<HTMLButtonElement>('[title="Next day"]')!.click())
 expect(Object.fromEntries(onParamsChange.mock.calls[0][0])).toEqual({client_id:'A',other:'1',day:'2026-12-23'})
})
