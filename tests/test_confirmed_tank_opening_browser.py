from test_financial_fact_service import station
from test_report_isolation_browser import workbench, ready, switch, save
from test_confirmed_tank_opening import saved_closing, PREVIOUS


def test_read_previous_closing_is_one_undoable_edit_and_survives_save(workbench):
    page,station,requests,tmp=workbench
    service,saved=saved_closing(station)
    service.confirm_tank_closing(PREVIOUS,station,saved['revision'])
    switch(page,'油交接班表')
    dock=page.get_by_role('group',name='价档合并操作栏',exact=True)
    assert dock.count()==0
    selection=page.get_by_role('checkbox',name='选择第1行合并',exact=True)
    selection.check();assert dock.is_visible()
    selection.uncheck();assert dock.count()==0
    page.get_by_role('button',name='油罐接班 / 交班操作',exact=True).click()
    actions=page.get_by_role('group',name='油罐接班与交班操作',exact=True)
    assert actions.evaluate('(el)=>document.activeElement===el')
    assert actions.locator('button').count()==2
    for button in actions.locator('button').all():assert button.bounding_box()['height']>=52
    actions.screenshot(path=str(tmp/'tank-actions-wide.png'))
    page.set_viewport_size({'width':600,'height':850})
    actions.scroll_into_view_if_needed()
    assert actions.bounding_box()['width']<=600
    actions.screenshot(path=str(tmp/'tank-actions-narrow.png'))
    page.set_viewport_size({'width':1440,'height':1000})
    # The already-open page is untouched until the user explicitly reads.
    assert page.evaluate('window.workbench.tankRows[1].opening_liters') is None
    page.get_by_role('button',name='读取前日交班',exact=True).click();ready(page)
    assert page.evaluate('window.workbench.tankRows.map(r=>r.opening_liters)')==[0,1000,2000,3000,4000]
    save(page)
    page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).click();ready(page)
    assert page.evaluate('window.workbench.tankRows.map(r=>r.opening_liters)')==[None]*5
    save(page)
    page.locator('.preview-top-actions').get_by_role('button',name='恢复上一步修改',exact=True).click();ready(page)
    save(page)
    page.reload();ready(page);switch(page,'油交接班表')
    assert page.evaluate('window.workbench.tankRows.map(r=>r.opening_liters)')==[0,1000,2000,3000,4000]


def test_confirm_button_requires_saved_complete_closing(workbench):
    page,station,requests,tmp=workbench
    switch(page,'油交接班表')
    page.get_by_role('button',name='确认本日交班读数',exact=True).click();ready(page)
    assert not page.evaluate('window.workbench.error')
    assert '请先填写并保存' in page.locator('.tank-confirm-guidance').inner_text()
    assert page.locator('.sheet-required-missing').count()==10
    page.evaluate('''() => { for(let i=0;i<5;i++) {
        window.workbench.applySheetLegacy(`tank.${i}.closing_total_height`, String(i*100));
        window.workbench.applySheetLegacy(`tank.${i}.closing_liters`, String(i*1000));
    }}''');ready(page)
    page.get_by_role('button',name='确认本日交班读数',exact=True).click();ready(page)
    assert not page.evaluate('window.workbench.error')
    assert '请先保存修改' in page.locator('.tank-confirm-guidance').inner_text()
    assert page.locator('.sheet-required-missing').count()==0
    save(page)
    page.get_by_role('button',name='确认本日交班读数',exact=True).click();ready(page)
    assert '交班读数已确认' in page.evaluate('window.workbench.successNotice')


def test_read_success_is_preserved_when_closing_is_incomplete(workbench):
    page,station,requests,tmp=workbench
    service,saved=saved_closing(station)
    service.confirm_tank_closing(PREVIOUS,station,saved['revision'])
    switch(page,'油交接班表')
    posts=[]
    page.on('request',lambda r:posts.append(r.url) if r.url.endswith('/confirm-tank-closing') else None)
    page.get_by_role('button',name='读取前日交班',exact=True).click();ready(page)
    page.get_by_role('button',name='确认本日交班读数',exact=True).click();ready(page)
    assert not posts
    assert '前日交班数据已填入' in page.locator('.tank-operation-notice').inner_text()
    assert '尚不能确认' in page.locator('.tank-confirm-guidance').inner_text()
    assert '失败' not in page.evaluate('window.workbench.reportStateLabel')
    page.locator('.tank-missing-links button').first.click()
    assert page.locator('.sheet-required-missing').first.evaluate('(el)=>document.activeElement===el')
    save(page)
    page.get_by_role('button',name='确认本日交班读数',exact=True).click();ready(page)
    assert not posts
    assert '请先填写并保存' in page.locator('.tank-confirm-guidance').inner_text()
    page.set_viewport_size({'width':600,'height':850})
    page.locator('.preview-tank-tools').screenshot(path=str(tmp/'validation-narrow.png'))


def test_confirmation_network_error_is_visible_next_to_tanks(workbench):
    page,station,requests,tmp=workbench
    switch(page,'油交接班表')
    page.evaluate("""() => {for(let i=0;i<5;i++)for(const f of ['closing_total_height','closing_liters'])window.workbench.applySheetLegacy(`tank.${i}.${f}`,'0');}""");ready(page)
    save(page)
    page.route('**/confirm-tank-closing',lambda r:r.abort('failed'))
    page.get_by_role('button',name='确认本日交班读数',exact=True).click();ready(page)
    assert page.evaluate('window.workbench.reportStateLabel')=='交班确认结果待核对'
    assert '确认结果待核对' in page.locator('.preview-tank-tools [role=alert]').inner_text()
