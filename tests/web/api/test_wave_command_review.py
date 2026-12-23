"""Clustering execution permission must not authorize order removal."""
from unittest.mock import Mock
import pytest
from Web.api import waves
from tests.web.api.test_operational_authorization import operational_app, submit


@pytest.mark.parametrize('handset',[False,True])
@pytest.mark.parametrize('command',['DEFER_REMAINDER','FINISH'])
def test_picker_clustering_grant_cannot_defer_or_finish(operational_app, monkeypatch, handset, command):
    mutate = Mock(return_value={'success':True})
    monkeypatch.setattr(waves,'_command_response',mutate)
    response=submit(operational_app,'/api/waves/1/status',{'status':'CLUSTERING'},'picker',method='PATCH',handset=handset)
    assert response.status_code == 200, response.json
    mutate.assert_called_once()
    mutate.reset_mock()
    response=submit(operational_app,'/api/waves/1/status',
                    {'status':command},'picker',method='PATCH',handset=handset)
    assert response.status_code == 403, response.json
    mutate.assert_not_called()
