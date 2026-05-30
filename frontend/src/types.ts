export interface Project {
  id: number;
  owner_id: number | null;
  name: string;
  data_type: string;
  crs: string;
  resolution: string;
  quality_preset: string;
  note: string;
  status: string;
  created_at: string;
}

export interface ProjectBatchDeleteResult {
  deleted_ids: number[];
  deleted_count: number;
}

export interface Upload {
  id: number;
  project_id: number;
  filename: string;
  size: number;
  content_type: string;
  created_at: string;
}

export interface Task {
  id: number;
  project_id: number;
  status: string;
  pipeline: string;
  config_json: string;
  progress: number;
  current_stage: string;
  error_message: string;
  created_at: string;
  updated_at: string;
}

export interface TaskLog {
  id: number;
  task_id: number;
  stage: string;
  message: string;
  created_at: string;
}

export interface Result {
  id: number;
  project_id: number;
  result_type: string;
  file_path: string;
  bounds: string;
  view_url: string;
  created_at: string;
}

export interface ProcessRequest {
  pipeline: string;
  use_gpu: boolean;
  gpu_index: number;
  matcher: string;
  quality: string;
  generate_dense_cloud: boolean;
  generate_mesh: boolean;
  generate_texture: boolean;
  generate_dsm: boolean;
  generate_tiles: boolean;
}

export interface ProjectStatus {
  project_id: number;
  status: string;
  stage: string;
  progress: number;
  message: string;
  task_id: number | null;
  pipeline: string;
}

export interface ProjectOutputItem {
  id: number;
  file_path: string;
  bounds: string;
  download_url: string;
  view_url: string;
}

export interface ProjectOutputs {
  project_id: number;
  outputs: Record<string, ProjectOutputItem>;
}

export interface FlightTrackPoint {
  filename: string;
  longitude: number;
  latitude: number;
  altitude: number | null;
  captured_at: string | null;
  order: number;
}

export interface FlightTrack {
  project_id: number;
  points: FlightTrackPoint[];
  bounds: [number, number, number, number] | null;
  image_total: number;
  parsed_count: number;
}
