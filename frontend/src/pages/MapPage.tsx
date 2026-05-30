import { AimOutlined, ArrowLeftOutlined, CloudDownloadOutlined } from '@ant-design/icons';
import { Button, Card, Checkbox, Col, Empty, List, Row, Slider, Space, Tag, Typography, message } from 'antd';
import maplibregl from 'maplibre-gl';
import { useEffect, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { api } from '../api';
import type { Project, Result } from '../types';

export function MapPage() {
  const { projectId } = useParams();
  const id = Number(projectId);
  const navigate = useNavigate();
  const mapRef = useRef<HTMLDivElement>(null);
  const mapInstance = useRef<maplibregl.Map | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [results, setResults] = useState<Result[]>([]);
  const [showBounds, setShowBounds] = useState(true);
  const [opacity, setOpacity] = useState(22);
  const [cursorLngLat, setCursorLngLat] = useState('');

  useEffect(() => {
    Promise.all([api.getProject(id), api.listResults(id)]).then(([projectData, resultData]) => {
      setProject(projectData);
      setResults(resultData);
    });
  }, [id]);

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
    map.on('mousemove', (event) => {
      setCursorLngLat(`${event.lngLat.lng.toFixed(6)}, ${event.lngLat.lat.toFixed(6)}`);
    });
    mapInstance.current = map;

    return () => {
      map.remove();
      mapInstance.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapInstance.current;
    if (!map || !map.getLayer('result-fill')) return;
    map.setLayoutProperty('result-fill', 'visibility', showBounds ? 'visible' : 'none');
    map.setLayoutProperty('result-line', 'visibility', showBounds ? 'visible' : 'none');
  }, [showBounds]);

  useEffect(() => {
    const map = mapInstance.current;
    if (!map || !map.getLayer('result-fill')) return;
    map.setPaintProperty('result-fill', 'fill-opacity', opacity / 100);
  }, [opacity]);

  useEffect(() => {
    const map = mapInstance.current;
    if (!map || results.length === 0) return;

    const boundedResult = results.find((result) => parseBounds(result.bounds));
    const firstBounds = boundedResult ? parseBounds(boundedResult.bounds) : null;
    if (!firstBounds) return;

    const addLayer = () => {
      const polygon = boundsToPolygon(firstBounds);
      if (map.getSource('result-bounds')) {
        (map.getSource('result-bounds') as maplibregl.GeoJSONSource).setData(polygon);
      } else {
        map.addSource('result-bounds', { type: 'geojson', data: polygon });
        map.addLayer({
          id: 'result-fill',
          type: 'fill',
          source: 'result-bounds',
          paint: { 'fill-color': '#2f7d6d', 'fill-opacity': 0.22 },
        });
        map.addLayer({
          id: 'result-line',
          type: 'line',
          source: 'result-bounds',
          paint: { 'line-color': '#1f5f8b', 'line-width': 2 },
        });
      }
      map.fitBounds(
        [
          [firstBounds[0], firstBounds[1]],
          [firstBounds[2], firstBounds[3]],
        ],
        { padding: 80, duration: 600 },
      );
    };

    if (map.isStyleLoaded()) addLayer();
    else map.once('load', addLayer);
  }, [results]);

  return (
    <Row gutter={[16, 16]}>
      <Col xs={24} lg={17}>
        <Card
          title={project?.name || '成果地图'}
          extra={
            <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(`/projects/${id}`)}>
              返回项目
            </Button>
          }
        >
          <div ref={mapRef} className="map-view" />
        </Card>
      </Col>
      <Col xs={24} lg={7}>
        <Card title="成果图层">
          {results.length === 0 ? (
            <Empty description="暂无成果" />
          ) : (
            <List
              dataSource={results}
              renderItem={(item) => (
                <List.Item
                  actions={[
                    <Button
                      key="download"
                      icon={<CloudDownloadOutlined />}
                      onClick={() =>
                        api
                          .downloadFile(api.downloadResultUrl(id, item.id), item.file_path.split(/[\\/]/).pop() || resultLabel(item.result_type))
                          .catch((error) => message.error(error instanceof Error ? error.message : '下载失败'))
                      }
                    />,
                  ]}
                >
                  <List.Item.Meta
                    avatar={<AimOutlined />}
                    title={
                      <Space>
                        <span>{resultLabel(item.result_type)}</span>
                        <Tag color={resultTagColor(item.result_type)}>{resultKind(item.result_type)}</Tag>
                      </Space>
                    }
                    description={item.bounds || '暂无经纬度范围，可下载成果文件检查'}
                  />
                </List.Item>
              )}
            />
          )}
        </Card>
        <Card title="图层控制" className="section-card">
          <Space direction="vertical" className="full-width">
            <Checkbox checked={showBounds} onChange={(event) => setShowBounds(event.target.checked)}>
              显示成果边界
            </Checkbox>
            <div>
              <Typography.Text type="secondary">边界填充透明度</Typography.Text>
              <Slider min={0} max={80} value={opacity} onChange={setOpacity} />
            </div>
            <Typography.Text type="secondary">鼠标坐标：{cursorLngLat || '移动到地图上查看'}</Typography.Text>
          </Space>
        </Card>
        <Card title="预留能力" className="section-card">
          <Typography.Paragraph>
            DEM/DSM COG 已作为真实成果登记；浏览器内栅格渲染将在接入 TiTiler 后启用。当前地图先显示成果边界与下载入口。
          </Typography.Paragraph>
        </Card>
      </Col>
    </Row>
  );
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

function resultKind(type: string) {
  if (type.endsWith('_geotiff')) return 'ODM 成果';
  if (type === 'odm_report') return '处理报告';
  if (type.endsWith('_cog')) return '真实 COG';
  if (type.includes('pointcloud') || type.startsWith('mesh_') || type === 'texture_model') return '三维成果';
  if (type === 'tiles' || type === 'potree_scene') return '在线浏览';
  if (type === 'report_html') return '处理报告';
  if (type === 'lidar_metadata') return '元数据';
  return '模拟成果';
}

function resultTagColor(type: string) {
  if (type.endsWith('_geotiff')) return 'blue';
  if (type === 'odm_report') return 'purple';
  if (type.endsWith('_cog')) return 'geekblue';
  if (type.includes('pointcloud') || type.startsWith('mesh_') || type === 'texture_model') return 'cyan';
  if (type === 'tiles' || type === 'potree_scene') return 'lime';
  if (type === 'report_html') return 'purple';
  if (type === 'lidar_metadata') return 'gold';
  return 'green';
}

function parseBounds(bounds: string): [number, number, number, number] | null {
  const values = bounds.split(',').map(Number);
  if (values.length !== 4 || values.some(Number.isNaN)) return null;
  return values as [number, number, number, number];
}

function boundsToPolygon(bounds: [number, number, number, number]) {
  const [minLng, minLat, maxLng, maxLat] = bounds;
  return {
    type: 'Feature' as const,
    properties: {},
    geometry: {
      type: 'Polygon' as const,
      coordinates: [
        [
          [minLng, minLat],
          [maxLng, minLat],
          [maxLng, maxLat],
          [minLng, maxLat],
          [minLng, minLat],
        ],
      ],
    },
  };
}
