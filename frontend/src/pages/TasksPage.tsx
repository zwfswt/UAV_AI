import { ReloadOutlined } from '@ant-design/icons';
import { Button, Space, Table, Tag, message } from 'antd';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import type { Project, Task } from '../types';

interface TaskRow extends Task {
  project_name: string;
}

export function TasksPage() {
  const [rows, setRows] = useState<TaskRow[]>([]);
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  async function load() {
    setLoading(true);
    try {
      const projects = await api.listProjects();
      const taskGroups = await Promise.all(projects.map((project: Project) => api.listProjectTasks(project.id)));
      setRows(
        taskGroups
          .flatMap((tasks, index) => tasks.map((task) => ({ ...task, project_name: projects[index].name })))
          .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)),
      );
    } catch (error) {
      message.error(error instanceof Error ? error.message : '加载任务失败');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  return (
    <>
      <div className="toolbar">
        <Space>
          <Button icon={<ReloadOutlined />} onClick={load}>
            刷新
          </Button>
        </Space>
      </div>
      <Table
        rowKey="id"
        loading={loading}
        dataSource={rows}
        pagination={{ pageSize: 10 }}
        onRow={(record) => ({ onClick: () => navigate(`/projects/${record.project_id}`) })}
        columns={[
          { title: '任务ID', dataIndex: 'id', width: 90 },
          { title: '项目', dataIndex: 'project_name' },
          {
            title: '状态',
            dataIndex: 'status',
            render: (status) => <Tag color={status === 'completed' ? 'green' : status === 'failed' ? 'red' : 'blue'}>{status}</Tag>,
          },
          { title: '阶段', dataIndex: 'current_stage' },
          { title: '进度', dataIndex: 'progress', render: (value) => `${value}%`, width: 90 },
          { title: '更新时间', dataIndex: 'updated_at', render: (value) => new Date(value).toLocaleString() },
        ]}
      />
    </>
  );
}
