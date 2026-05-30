import {
  CloudDownloadOutlined,
  CloudUploadOutlined,
  DeleteOutlined,
  EnvironmentOutlined,
  PlayCircleOutlined,
  StopOutlined,
} from '@ant-design/icons';
import { Alert, Button, Card, Checkbox, Col, Descriptions, Empty, Form, InputNumber, List, Modal, Popconfirm, Progress, Row, Select, Space, Tag, Timeline, Upload, message } from 'antd';
import type { UploadProps } from 'antd';
import maplibregl from 'maplibre-gl';
import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { api } from '../api';
import type { FlightTrack, FlightTrackPoint, ProcessRequest, Project, ProjectOutputs, ProjectStatus, Result, Task, TaskLog, Upload as UploadItem } from '../types';

export function ProjectDetailPage() {
  const { projectId } = useParams();
  const id = Number(projectId);
  const navigate = useNavigate();
  const [processForm] = Form.useForm<ProcessRequest>();
  const [project, setProject] = useState<Project | null>(null);
  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [task, setTask] = useState<Task | null>(null);
  const [logs, setLogs] = useState<TaskLog[]>([]);
  const [results, setResults] = useState<Result[]>([]);
  const [flightTrack, setFlightTrack] = useState<FlightTrack | null>(null);
  const [projectStatus, setProjectStatus] = useState<ProjectStatus | null>(null);
  const [projectOutputs, setProjectOutputs] = useState<ProjectOutputs | null>(null);
  const [running, setRunning] = useState(false);
  const [processingModalOpen, setProcessingModalOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [activeTaskId, setActiveTaskId] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadPercent, setUploadPercent] = useState(0);
  const [uploadFileName, setUploadFileName] = useState('');
  const [uploadStatusText, setUploadStatusText] = useState('准备上传');
  const uploadXhrRef = useRef<XMLHttpRequest | null>(null);
  const uploadCancelledRef = useRef(false);
  const logScrollRef = useRef<HTMLDivElement | null>(null);
  const taskSocketRef = useRef<WebSocket | null>(null);

  const locked = uploading;
  const canStart = uploads.length > 0 && !running && !locked;
  const allowedExtensions = ['.zip', '.jpg', '.jpeg', '.tif', '.tiff', '.dng', '.las', '.laz'];
  const outputCount = projectOutputs ? Object.keys(projectOutputs.outputs).length : results.length;

  async function load() {
    const [projectData, uploadData, logData, resultData, taskData, trackData, statusData, outputData] = await Promise.all([
      api.getProject(id),
      api.listUploads(id),
      api.getProjectLogs(id),
      api.listResults(id),
      api.listProjectTasks(id),
      api.getFlightTrack(id),
      api.getProjectStatus(id),
      api.getProjectOutputs(id),
    ]);
    setProject(projectData);
    setUploads(uploadData);
    setLogs(logData);
    setResults(resultData);
    setFlightTrack(trackData);
    setProjectStatus(statusData);
    setProjectOutputs(outputData);
    const latestTask = taskData[0];
    if (latestTask) {
      setTask(latestTask);
      const shouldReconnect = latestTask.status === 'queued' || latestTask.status === 'running';
      setRunning(shouldReconnect);
      if (shouldReconnect) {
        setActiveTaskId(latestTask.id);
        setProcessingModalOpen(true);
        connectWebSocket(latestTask.id);
      }
    }
  }

  useEffect(() => {
    load().catch((error) => message.error(error instanceof Error ? error.message : '加载项目失败'));
    return () => {
      taskSocketRef.current?.close();
    };
  }, [id]);

  useEffect(() => {
    const element = logScrollRef.current;
    if (!element) return;
    element.scrollTop = element.scrollHeight;
  }, [logs, processingModalOpen]);

  useEffect(() => {
    if (!project) return;
    processForm.setFieldsValue({
      pipeline: project.data_type === 'lidar' ? 'lidar' : 'colmap_openmvs',
      quality: project.resolution || 'medium',
    });
  }, [project, processForm]);

  const uploadProps: UploadProps = {
    multiple: true,
    showUploadList: false,
    disabled: locked,
    beforeUpload: (file, fileList) => {
      const latestFile = fileList[fileList.length - 1];
      if (file.uid === latestFile.uid) {
        void handleSelectedFiles(fileList as File[]);
      }
      return Upload.LIST_IGNORE;
    },
  };

  function closeUploadModal() {
    uploadXhrRef.current = null;
    uploadCancelledRef.current = false;
    setUploading(false);
    setUploadPercent(0);
    setUploadFileName('');
    setUploadStatusText('准备上传');
  }

  function cancelUpload() {
    if (!uploadXhrRef.current) return;
    uploadCancelledRef.current = true;
    setUploadStatusText('正在取消上传');
    uploadXhrRef.current.abort();
  }

  async function handleSelectedFiles(files: File[]) {
    if (uploading || files.length === 0) return;
    const validationError = validateUploadFiles(files);
    if (validationError) {
      message.error(validationError);
      return;
    }

    uploadCancelledRef.current = false;
    setUploading(true);
    setUploadPercent(0);
    setUploadFileName(files.length === 1 ? files[0].name : `${files.length} 个文件`);
    setUploadStatusText('正在上传，请勿进行其他操作');

    try {
      if (files.length === 1) {
        await uploadSingleFile(files[0]);
      } else if (files.every(isImageUpload)) {
        await uploadImageBatch(files);
      } else {
        await uploadFilesSequentially(files);
      }
      message.success('上传完成');
      setUploadStatusText('上传完成，正在刷新列表');
      await load();
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        message.info('上传已取消');
      } else {
        message.error(error instanceof Error ? error.message : '上传失败');
      }
      await load().catch(() => undefined);
    } finally {
      closeUploadModal();
    }
  }

  function validateUploadFiles(files: File[]) {
    const maxSize = 80 * 1024 * 1024 * 1024;
    const invalidType = files.find((file) => !allowedExtensions.some((ext) => file.name.toLowerCase().endsWith(ext)));
    if (invalidType) return `不支持的文件类型：${invalidType.name}`;
    const oversize = files.find((file) => file.size > maxSize);
    if (oversize) return `文件超过 80GB 限制：${oversize.name}`;
    return '';
  }

  function isImageUpload(file: File) {
    return ['.jpg', '.jpeg', '.tif', '.tiff', '.dng'].some((ext) => file.name.toLowerCase().endsWith(ext));
  }

  async function uploadSingleFile(file: File) {
    setUploadFileName(file.name);
    await api.uploadWithProgress(id, file, {
      onStart: (xhr) => {
        uploadXhrRef.current = xhr;
      },
      onProgress: (percent) => {
        setUploadPercent(percent);
        setUploadStatusText(percent >= 100 ? '上传完成，正在刷新列表' : '正在上传，请勿进行其他操作');
      },
    });
  }

  async function uploadImageBatch(files: File[]) {
    setUploadFileName(`${files.length} 张图片`);
    await api.uploadImagesWithProgress(id, files, {
      onStart: (xhr) => {
        uploadXhrRef.current = xhr;
      },
      onProgress: (percent) => {
        setUploadPercent(percent);
        setUploadStatusText(percent >= 100 ? '上传完成，正在刷新列表' : `正在批量上传图片（${files.length} 张）`);
      },
    });
  }

  async function uploadFilesSequentially(files: File[]) {
    for (const [index, file] of files.entries()) {
      if (uploadCancelledRef.current) throw new DOMException('上传已取消', 'AbortError');
      setUploadFileName(file.name);
      setUploadStatusText(`正在上传 ${index + 1}/${files.length}`);
      await api.uploadWithProgress(id, file, {
        onStart: (xhr) => {
          uploadXhrRef.current = xhr;
        },
        onProgress: (percent) => {
          const totalPercent = Math.min(99, Math.round(((index + percent / 100) / files.length) * 100));
          setUploadPercent(totalPercent);
          setUploadStatusText(`正在上传 ${index + 1}/${files.length}`);
        },
      });
    }
    setUploadPercent(100);
  }

  async function startTask() {
    try {
      const values = await processForm.validateFields();
      const started = await api.process(id, values);
      setTask(started);
      setRunning(true);
      setActiveTaskId(started.id);
      setProcessingModalOpen(true);
      setCancelling(false);
      setLogs(await api.getTaskLogs(started.id));
      connectWebSocket(started.id);
    } catch (error) {
      message.error(error instanceof Error ? error.message : '启动任务失败');
    }
  }

  async function cancelTask() {
    const taskId = activeTaskId ?? task?.id;
    if (!taskId) return;
    setCancelling(true);
    try {
      const cancelled = await api.cancelTask(taskId);
      setTask(cancelled);
      setRunning(false);
      setProcessingModalOpen(false);
      setActiveTaskId(null);
      message.success('任务已取消');
      load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : '取消任务失败');
    } finally {
      setCancelling(false);
    }
  }

  async function deleteProject() {
    try {
      await api.deleteProject(id);
      message.success('项目已删除');
      navigate('/');
    } catch (error) {
      message.error(error instanceof Error ? error.message : '删除项目失败');
    }
  }

  async function deleteUpload(uploadId: number) {
    try {
      await api.deleteUpload(id, uploadId);
      message.success('文件已删除');
      await load();
    } catch (error) {
      message.error(error instanceof Error ? error.message : '删除文件失败');
    }
  }

  function connectWebSocket(taskId: number) {
    taskSocketRef.current?.close();
    const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const socket = new WebSocket(`${protocol}://${window.location.host}/ws/tasks/${taskId}`);
    taskSocketRef.current = socket;
    socket.onmessage = (event) => {
      const payload = JSON.parse(event.data);
      if (payload.type === 'progress') {
        setTask((current) =>
          current
            ? {
                ...current,
                status: payload.status,
                progress: payload.progress,
                current_stage: payload.stage,
              }
            : current,
        );
        setLogs((current) => [
          ...current,
          {
            id: Date.now(),
            task_id: taskId,
            stage: payload.stage,
            message: payload.message,
            created_at: new Date().toISOString(),
          },
        ]);
        if (payload.progress >= 100) {
          setRunning(false);
          setProcessingModalOpen(false);
          setActiveTaskId(null);
          setCancelling(false);
          setTimeout(load, 300);
          socket.close();
        }
      }
      if (payload.type === 'error') {
        setRunning(false);
        setProcessingModalOpen(false);
        setActiveTaskId(null);
        setCancelling(false);
        message.error(payload.message);
      }
      if (payload.type === 'cancelled') {
        setTask((current) =>
          current
            ? {
                ...current,
                status: 'cancelled',
                progress: payload.progress ?? current.progress,
                current_stage: payload.stage ?? '已取消',
              }
            : current,
        );
        setLogs((current) => [
          ...current,
          {
            id: Date.now(),
            task_id: taskId,
            stage: payload.stage ?? '已取消',
            message: payload.message ?? '用户取消了任务',
            created_at: new Date().toISOString(),
          },
        ]);
        setRunning(false);
        setProcessingModalOpen(false);
        setActiveTaskId(null);
        setCancelling(false);
        message.success('任务已取消');
        setTimeout(load, 300);
        socket.close();
      }
    };
    socket.onclose = () => {
      if (taskSocketRef.current === socket) {
        taskSocketRef.current = null;
      }
    };
  }

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={16}>
        <Card
          title={project?.name || '项目详情'}
          extra={<Tag color={project?.status === 'completed' ? 'green' : 'blue'}>{project?.status}</Tag>}
        >
          {project && (
            <Descriptions size="small" column={{ xs: 1, sm: 2, md: 4 }} className="project-params">
              <Descriptions.Item label="数据类型">{project.data_type}</Descriptions.Item>
              <Descriptions.Item label="坐标系">{project.crs}</Descriptions.Item>
              <Descriptions.Item label="分辨率">{project.resolution}</Descriptions.Item>
              <Descriptions.Item label="质量预设">{project.quality_preset}</Descriptions.Item>
            </Descriptions>
          )}
          {projectStatus && (
            <div className="project-status-strip">
              <div>
                <span>任务状态</span>
                <Tag color={statusColor(projectStatus.status)}>{projectStatus.status}</Tag>
              </div>
              <div>
                <span>处理管线</span>
                <strong>{pipelineLabel(projectStatus.pipeline || processForm.getFieldValue('pipeline'))}</strong>
              </div>
              <div>
                <span>当前阶段</span>
                <strong>{projectStatus.stage || '等待处理'}</strong>
              </div>
              <div>
                <span>进度</span>
                <strong>{projectStatus.progress}%</strong>
              </div>
              <div>
                <span>成果</span>
                <strong>{outputCount} 项</strong>
              </div>
            </div>
          )}
          <Space wrap className="action-row">
            <Upload {...uploadProps}>
              <Button icon={<CloudUploadOutlined />}>上传数据（ZIP/图片/LAS/LAZ）</Button>
            </Upload>
            <Button type="primary" icon={<PlayCircleOutlined />} disabled={!canStart} onClick={startTask}>
              开始处理
            </Button>
            <Button icon={<StopOutlined />} disabled={!running || !task || locked} onClick={cancelTask}>
              取消任务
            </Button>
            <Button icon={<EnvironmentOutlined />} disabled={results.length === 0 || locked} onClick={() => navigate('map')}>
              查看成果地图
            </Button>
            <Popconfirm title="删除项目并清理本地数据？" onConfirm={deleteProject} okText="删除" cancelText="取消">
              <Button danger icon={<DeleteOutlined />} disabled={locked}>
                删除项目
              </Button>
            </Popconfirm>
          </Space>
          <Card size="small" title="处理参数" className="process-params-card">
            <Alert
              type="warning"
              showIcon
              className="process-mode-alert"
              message="COLMAP/OpenMVS 当前为开发模式"
              description="当前环境未配置真实 COLMAP/OpenMVS/PDAL/GDAL，处理会生成开发占位成果，用于先跑通上传、任务、日志和成果下载流程。"
            />
            <Form
              form={processForm}
              layout="vertical"
              initialValues={{
                pipeline: project?.data_type === 'lidar' ? 'lidar' : 'colmap_openmvs',
                use_gpu: true,
                gpu_index: 0,
                matcher: 'spatial',
                quality: project?.resolution || 'medium',
                generate_dense_cloud: true,
                generate_mesh: true,
                generate_texture: true,
                generate_dsm: true,
                generate_tiles: true,
              }}
            >
              <Row gutter={12}>
                <Col xs={24} md={8}>
                  <Form.Item name="pipeline" label="处理管线">
                    <Select
                      options={[
                        { label: 'COLMAP/OpenMVS 可见光', value: 'colmap_openmvs' },
                        { label: 'OpenDroneMap 备选', value: 'odm' },
                        { label: 'L2 LiDAR', value: 'lidar' },
                      ]}
                    />
                  </Form.Item>
                </Col>
                <Col xs={24} md={8}>
                  <Form.Item name="matcher" label="匹配方式">
                    <Select
                      options={[
                        { label: '空间匹配（GPS影像）', value: 'spatial' },
                        { label: '穷举匹配', value: 'exhaustive' },
                      ]}
                    />
                  </Form.Item>
                </Col>
                <Col xs={24} md={8}>
                  <Form.Item name="quality" label="质量预设">
                    <Select
                      options={[
                        { label: '低', value: 'low' },
                        { label: '中', value: 'medium' },
                        { label: '高', value: 'high' },
                      ]}
                    />
                  </Form.Item>
                </Col>
                <Col xs={24} md={8}>
                  <Form.Item name="use_gpu" valuePropName="checked">
                    <Checkbox>使用 GPU</Checkbox>
                  </Form.Item>
                </Col>
                <Col xs={24} md={8}>
                  <Form.Item name="gpu_index" label="GPU 编号">
                    <InputNumber min={0} precision={0} className="full-width" />
                  </Form.Item>
                </Col>
                <Col xs={24} md={8}>
                  <Space wrap>
                    <Form.Item name="generate_dense_cloud" valuePropName="checked">
                      <Checkbox>稠密点云</Checkbox>
                    </Form.Item>
                    <Form.Item name="generate_mesh" valuePropName="checked">
                      <Checkbox>网格</Checkbox>
                    </Form.Item>
                    <Form.Item name="generate_texture" valuePropName="checked">
                      <Checkbox>纹理</Checkbox>
                    </Form.Item>
                    <Form.Item name="generate_dsm" valuePropName="checked">
                      <Checkbox>DSM</Checkbox>
                    </Form.Item>
                    <Form.Item name="generate_tiles" valuePropName="checked">
                      <Checkbox>瓦片</Checkbox>
                    </Form.Item>
                  </Space>
                </Col>
              </Row>
            </Form>
          </Card>
          <FlightTrackMap track={flightTrack} />
        </Card>

      </Col>
      <Col xs={24} lg={8}>
        <Card title="上传文件">
          <List
            dataSource={uploads}
            locale={{ emptyText: '尚未上传文件' }}
            renderItem={(item) => (
              <List.Item>
                <List.Item.Meta title={item.filename} description={`${(item.size / 1024).toFixed(1)} KB`} />
                <Button
                  icon={<CloudDownloadOutlined />}
                  disabled={locked || running}
                  onClick={() => api.downloadFile(api.downloadUploadUrl(id, item.id), item.filename)}
                />
                <Popconfirm title="删除该上传文件？" onConfirm={() => deleteUpload(item.id)} okText="删除" cancelText="取消">
                  <Button danger icon={<DeleteOutlined />} disabled={locked || running} />
                </Popconfirm>
              </List.Item>
            )}
          />
        </Card>
        <Card title="成果" className="section-card">
          <List
            dataSource={results}
            locale={{ emptyText: '处理完成后生成成果' }}
            renderItem={(item) => (
              <List.Item>
                <List.Item.Meta title={resultLabel(item.result_type)} description={item.bounds || item.result_type} />
                <Button
                  icon={<CloudDownloadOutlined />}
                  disabled={locked}
                  onClick={() => api.downloadFile(api.downloadResultUrl(id, item.id), item.file_path.split(/[\\/]/).pop() || 'result.json')}
                />
              </List.Item>
            )}
          />
        </Card>
      </Col>
      <Modal
        title="处理日志"
        open={processingModalOpen}
        closable={false}
        maskClosable={false}
        keyboard={false}
        centered
        width={720}
        footer={[
          <Button key="cancel-task" danger icon={<StopOutlined />} loading={cancelling} disabled={!activeTaskId} onClick={cancelTask}>
            取消任务
          </Button>,
        ]}
      >
        <div className="processing-modal-body">
          <Progress percent={task?.progress ?? 0} status={cancelling ? 'exception' : 'active'} />
          <div className="stage-text">{cancelling ? '正在取消任务，请稍候' : task?.current_stage || '等待处理日志'}</div>
          <div ref={logScrollRef} className="processing-log-scroll">
            {logs.length === 0 ? (
              <Empty description="暂无处理日志" />
            ) : (
              <Timeline
                items={logs.map((log) => ({
                  children: (
                    <span>
                      <b>{log.stage}</b>：{log.message}
                    </span>
                  ),
                }))}
              />
            )}
          </div>
        </div>
      </Modal>
      <Modal
        title="正在上传数据"
        open={uploading}
        closable={false}
        maskClosable={false}
        keyboard={false}
        centered
        footer={[
          <Button key="cancel" danger onClick={cancelUpload} disabled={!uploadXhrRef.current || uploadPercent >= 100}>
            取消上传
          </Button>,
        ]}
      >
        <div className="upload-modal-body">
          <div className="upload-file-name">{uploadFileName}</div>
          <Progress percent={uploadPercent} status={uploadPercent >= 100 ? 'success' : 'active'} />
          <div className="stage-text">{uploadStatusText}</div>
        </div>
      </Modal>
    </Row>
  );
}

function FlightTrackMap({ track }: { track: FlightTrack | null }) {
  const mapRef = useRef<HTMLDivElement>(null);
  const mapInstance = useRef<maplibregl.Map | null>(null);
  const pointCount = track?.points.length ?? 0;

  useEffect(() => {
    if (!mapRef.current || mapInstance.current) return;
    const map = new maplibregl.Map({
      container: mapRef.current,
      style: {
        version: 8,
        sources: {
          osm: {
            type: 'raster',
            tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
            tileSize: 256,
            attribution: 'OpenStreetMap',
          },
        },
        layers: [{ id: 'osm', type: 'raster', source: 'osm' }],
      },
      center: [114.305, 30.558],
      zoom: 12,
    });
    map.addControl(new maplibregl.NavigationControl(), 'top-right');
    mapInstance.current = map;
    return () => {
      map.remove();
      mapInstance.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapInstance.current;
    if (!map) return;

    const renderTrack = () => {
      const points = track?.points ?? [];
      const data = trackToGeoJson(points);
      if (map.getSource('flight-track')) {
        (map.getSource('flight-track') as maplibregl.GeoJSONSource).setData(data);
      } else {
        map.addSource('flight-track', { type: 'geojson', data });
        map.addLayer({
          id: 'flight-track-line',
          type: 'line',
          source: 'flight-track',
          filter: ['==', ['geometry-type'], 'LineString'],
          paint: { 'line-color': '#1f5f8b', 'line-width': 3 },
        });
        map.addLayer({
          id: 'flight-track-points',
          type: 'circle',
          source: 'flight-track',
          filter: ['==', ['geometry-type'], 'Point'],
          paint: {
            'circle-color': '#d7b35a',
            'circle-radius': 5,
            'circle-stroke-color': '#17333a',
            'circle-stroke-width': 1.5,
          },
        });
        map.on('click', 'flight-track-points', (event) => {
          const feature = event.features?.[0];
          const coordinates = feature?.geometry.type === 'Point' ? feature.geometry.coordinates.slice() : null;
          if (!coordinates) return;
          new maplibregl.Popup()
            .setLngLat(coordinates as [number, number])
            .setHTML(
              `<strong>${feature?.properties?.filename ?? ''}</strong><br/>经度：${Number(coordinates[0]).toFixed(6)}<br/>纬度：${Number(coordinates[1]).toFixed(6)}${
                feature?.properties?.altitude ? `<br/>高程：${feature.properties.altitude} m` : ''
              }`,
            )
            .addTo(map);
        });
      }

      if (track?.bounds) {
        map.fitBounds(
          [
            [track.bounds[0], track.bounds[1]],
            [track.bounds[2], track.bounds[3]],
          ],
          { padding: 60, duration: 500 },
        );
      }
    };

    if (map.isStyleLoaded()) renderTrack();
    else map.once('load', renderTrack);
  }, [track]);

  return (
    <div className="flight-track-panel">
      <div className="flight-track-header">
        <strong>飞行轨迹</strong>
        {track && (
          <span>
            图片 {track.image_total} 张，读取坐标 {track.parsed_count} 张
          </span>
        )}
      </div>
      <div ref={mapRef} className="flight-track-map" />
      {pointCount === 0 && (
        <div className="flight-track-empty">
          <Empty description={track && track.image_total > 0 ? '未读取到经纬度' : '上传无人机 ZIP 后显示轨迹'} />
        </div>
      )}
    </div>
  );
}

function trackToGeoJson(points: FlightTrackPoint[]) {
  const sorted = [...points].sort((a, b) => a.order - b.order);
  const pointFeatures = sorted.map((point) => ({
    type: 'Feature' as const,
    properties: {
      filename: point.filename,
      altitude: point.altitude,
      order: point.order,
    },
    geometry: {
      type: 'Point' as const,
      coordinates: [point.longitude, point.latitude],
    },
  }));
  const lineFeature = {
    type: 'Feature' as const,
    properties: {},
    geometry: {
      type: 'LineString' as const,
      coordinates: sorted.map((point) => [point.longitude, point.latitude]),
    },
  };
  return {
    type: 'FeatureCollection' as const,
    features: sorted.length > 1 ? [lineFeature, ...pointFeatures] : pointFeatures,
  };
}

function resultLabel(type: string) {
  if (type === 'orthophoto_geotiff') return '正射影像 GeoTIFF';
  if (type === 'orthophoto_cog') return '正射影像 COG';
  if (type === 'dsm_geotiff') return 'DSM GeoTIFF';
  if (type === 'dtm_geotiff') return 'DTM/DEM GeoTIFF';
  if (type === 'odm_report') return 'ODM 处理报告';
  if (type === 'dem_cog') return 'DEM COG';
  if (type === 'dsm_cog') return 'DSM COG';
  if (type === 'pointcloud_laz') return '点云 LAZ';
  if (type === 'mesh_ply') return 'PLY 网格/点云';
  if (type === 'mesh_obj') return 'OBJ 网格';
  if (type === 'texture_model') return '纹理模型';
  if (type === 'tiles') return '地图瓦片';
  if (type === 'potree_scene') return 'Potree 点云场景';
  if (type === 'report_html') return 'HTML 处理报告';
  if (type === 'lidar_metadata') return 'LiDAR 元数据';
  if (type === 'mock_map') return '模拟地图成果';
  return type;
}

function pipelineLabel(pipeline: string) {
  if (pipeline === 'colmap_openmvs') return 'COLMAP/OpenMVS';
  if (pipeline === 'odm') return 'OpenDroneMap';
  if (pipeline === 'lidar') return 'L2 LiDAR';
  return pipeline || '未选择';
}

function statusColor(status: string) {
  if (status === 'completed') return 'green';
  if (status === 'failed') return 'red';
  if (status === 'cancelled') return 'orange';
  if (status === 'running' || status === 'queued') return 'blue';
  if (status === 'uploaded') return 'cyan';
  return 'default';
}
