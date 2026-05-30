import { DeleteOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { Button, Form, Input, Modal, Popconfirm, Select, Space, Table, Tag, message } from 'antd';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import type { Project } from '../types';

export function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [selectedProjectIds, setSelectedProjectIds] = useState<number[]>([]);
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm();
  const navigate = useNavigate();
  const blockedProjectCount = projects.filter((project) => !canDeleteProject(project)).length;

  async function load() {
    setLoading(true);
    try {
      setProjects(await api.listProjects());
    } catch (error) {
      message.error(error instanceof Error ? error.message : '加载项目失败');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function createProject() {
    const values = await form.validateFields();
    const project = await api.createProjectWithParams(values);
    message.success('项目已创建');
    setOpen(false);
    form.resetFields();
    navigate(`/projects/${project.id}`);
  }

  async function deleteSelectedProjects() {
    if (selectedProjectIds.length === 0) return;
    setDeleting(true);
    try {
      const result = await api.deleteProjects(selectedProjectIds);
      message.success(`已删除 ${result.deleted_count} 个项目`);
      setSelectedProjectIds([]);
      await load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : '批量删除项目失败');
    } finally {
      setDeleting(false);
    }
  }

  return (
    <>
      <div className="toolbar">
        <Space>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>
            新建项目
          </Button>
          <Button icon={<ReloadOutlined />} onClick={load}>
            刷新
          </Button>
          <Popconfirm
            title={`删除选中的 ${selectedProjectIds.length} 个项目？`}
            description={`将同时清理本地上传、成果、分片和工作目录。${blockedProjectCount > 0 ? `已自动排除 ${blockedProjectCount} 个排队或运行中的项目。` : ''}`}
            okText="删除"
            cancelText="取消"
            okButtonProps={{ danger: true, loading: deleting }}
            onConfirm={deleteSelectedProjects}
          >
            <Button danger icon={<DeleteOutlined />} disabled={selectedProjectIds.length === 0} loading={deleting}>
              删除选中{selectedProjectIds.length > 0 ? `（${selectedProjectIds.length}）` : ''}
            </Button>
          </Popconfirm>
        </Space>
      </div>
      <Table
        rowKey="id"
        loading={loading || deleting}
        dataSource={projects}
        pagination={false}
        rowSelection={{
          selectedRowKeys: selectedProjectIds,
          onChange: (keys) => setSelectedProjectIds(keys.map(Number)),
          getCheckboxProps: (record) => ({
            disabled: !canDeleteProject(record),
            title: canDeleteProject(record) ? '选择删除' : '排队或运行中的项目不能删除',
          }),
        }}
        onRow={(record) => ({ onClick: () => navigate(`/projects/${record.id}`) })}
        columns={[
          { title: '项目名称', dataIndex: 'name' },
          { title: '数据类型', dataIndex: 'data_type' },
          {
            title: '状态',
            dataIndex: 'status',
            render: (status) => <Tag color={status === 'completed' ? 'green' : 'blue'}>{status}</Tag>,
          },
          { title: '创建时间', dataIndex: 'created_at', render: (value) => new Date(value).toLocaleString() },
        ]}
      />
      <Modal title="新建 UAV 项目" open={open} onOk={createProject} onCancel={() => setOpen(false)}>
        <Form
          form={form}
          layout="vertical"
          initialValues={{ data_type: 'mixed', crs: 'WGS84 UTM', resolution: 'medium', quality_preset: 'standard' }}
        >
          <Form.Item name="name" label="项目名称" rules={[{ required: true, message: '请输入项目名称' }]}>
            <Input placeholder="例如：武汉东湖 L2+P1 航测" />
          </Form.Item>
          <Form.Item name="data_type" label="数据类型">
            <Select
              options={[
                { label: 'P1 + L2 混合', value: 'mixed' },
                { label: 'P1 可见光', value: 'optical' },
                { label: 'L2 LiDAR', value: 'lidar' },
              ]}
            />
          </Form.Item>
          <Form.Item name="crs" label="坐标系">
            <Select
              options={[
                { label: 'WGS84 UTM', value: 'WGS84 UTM' },
                { label: 'GCS WGS84', value: 'GCS WGS84' },
                { label: 'CGCS2000', value: 'CGCS2000' },
              ]}
            />
          </Form.Item>
          <Form.Item name="resolution" label="成果分辨率">
            <Select
              options={[
                { label: '低', value: 'low' },
                { label: '中', value: 'medium' },
                { label: '高', value: 'high' },
              ]}
            />
          </Form.Item>
          <Form.Item name="quality_preset" label="质量预设">
            <Select
              options={[
                { label: '快速', value: 'fast' },
                { label: '标准', value: 'standard' },
                { label: '高质量', value: 'high' },
              ]}
            />
          </Form.Item>
          <Form.Item name="note" label="备注">
            <Input.TextArea rows={3} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

function canDeleteProject(project: Project) {
  return project.status !== 'queued' && project.status !== 'running';
}
