import { LogoutOutlined, RadarChartOutlined, UnorderedListOutlined } from '@ant-design/icons';
import { Button, Layout, Space, Typography } from 'antd';
import { Outlet, useNavigate } from 'react-router-dom';
import { clearToken } from '../api';

const { Header, Content } = Layout;

export function AppLayout() {
  const navigate = useNavigate();

  return (
    <Layout className="app-shell">
      <Header className="topbar">
        <div className="brand" onClick={() => navigate('/')}>
          <RadarChartOutlined />
          <span>UAV 智能拼图平台</span>
        </div>
        <Space>
          <Button icon={<UnorderedListOutlined />} onClick={() => navigate('/tasks')}>
            任务队列
          </Button>
          <Button
            icon={<LogoutOutlined />}
            onClick={() => {
              clearToken();
              navigate('/login');
            }}
          >
            退出
          </Button>
        </Space>
      </Header>
      <Content className="page">
        <Typography.Title level={3} className="page-title">
          内网航测处理工作台
        </Typography.Title>
        <Outlet />
      </Content>
    </Layout>
  );
}
