import type { FlightTrack, ProcessRequest, Project, ProjectBatchDeleteResult, ProjectOutputs, ProjectStatus, Result, Task, TaskLog, Upload } from './types';

const API_BASE = '/api';

export interface UploadProgressCallbacks {
  onProgress?: (percent: number) => void;
  onStart?: (xhr: XMLHttpRequest) => void;
}

export function getToken() {
  return localStorage.getItem('uav_token');
}

export function setToken(token: string) {
  localStorage.setItem('uav_token', token);
}

export function clearToken() {
  localStorage.removeItem('uav_token');
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (!(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');

  const response = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(body.detail || '请求失败');
  }
  return response.json() as Promise<T>;
}

export const api = {
  async login(username: string, password: string) {
    return request<{ token: string; username: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    });
  },
  listProjects() {
    return request<Project[]>('/projects');
  },
  createProject(payload: { name: string; data_type: string; note: string }) {
    return request<Project>('/projects', { method: 'POST', body: JSON.stringify(payload) });
  },
  createProjectWithParams(payload: {
    name: string;
    data_type: string;
    crs: string;
    resolution: string;
    quality_preset: string;
    note: string;
  }) {
    return request<Project>('/projects', { method: 'POST', body: JSON.stringify(payload) });
  },
  getProject(projectId: number) {
    return request<Project>(`/projects/${projectId}`);
  },
  listUploads(projectId: number) {
    return request<Upload[]>(`/projects/${projectId}/uploads`);
  },
  getFlightTrack(projectId: number) {
    return request<FlightTrack>(`/projects/${projectId}/flight-track`);
  },
  deleteProject(projectId: number) {
    return request<Project>(`/projects/${projectId}`, { method: 'DELETE' });
  },
  deleteProjects(projectIds: number[]) {
    return request<ProjectBatchDeleteResult>('/projects/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ project_ids: projectIds }),
    });
  },
  deleteUpload(projectId: number, uploadId: number) {
    return request<Upload>(`/projects/${projectId}/uploads/${uploadId}`, { method: 'DELETE' });
  },
  upload(projectId: number, file: File) {
    const formData = new FormData();
    formData.append('file', file);
    return request<Upload>(`/projects/${projectId}/upload`, { method: 'POST', body: formData });
  },
  uploadImages(projectId: number, files: File[]) {
    const formData = new FormData();
    files.forEach((file) => formData.append('files', file));
    return request<Upload[]>(`/projects/${projectId}/images`, { method: 'POST', body: formData });
  },
  uploadWithProgress(projectId: number, file: File, callbacks: UploadProgressCallbacks = {}) {
    return new Promise<Upload>((resolve, reject) => {
      const formData = new FormData();
      formData.append('file', file);

      const xhr = new XMLHttpRequest();
      callbacks.onStart?.(xhr);
      xhr.open('POST', `${API_BASE}/projects/${projectId}/upload`);

      const token = getToken();
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);

      xhr.upload.onprogress = (event) => {
        if (!event.lengthComputable) return;
        callbacks.onProgress?.(Math.min(99, Math.round((event.loaded / event.total) * 100)));
      };

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          callbacks.onProgress?.(100);
          resolve(JSON.parse(xhr.responseText) as Upload);
          return;
        }
        try {
          const body = JSON.parse(xhr.responseText);
          reject(new Error(body.detail || '上传失败'));
        } catch {
          reject(new Error(xhr.statusText || '上传失败'));
        }
      };

      xhr.onerror = () => reject(new Error('上传失败，请检查网络或后端服务'));
      xhr.onabort = () => reject(new DOMException('上传已取消', 'AbortError'));
      xhr.send(formData);
    });
  },
  uploadImagesWithProgress(projectId: number, files: File[], callbacks: UploadProgressCallbacks = {}) {
    return new Promise<Upload[]>((resolve, reject) => {
      const formData = new FormData();
      files.forEach((file) => formData.append('files', file));

      const xhr = new XMLHttpRequest();
      callbacks.onStart?.(xhr);
      xhr.open('POST', `${API_BASE}/projects/${projectId}/images`);

      const token = getToken();
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);

      xhr.upload.onprogress = (event) => {
        if (!event.lengthComputable) return;
        callbacks.onProgress?.(Math.min(99, Math.round((event.loaded / event.total) * 100)));
      };

      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          callbacks.onProgress?.(100);
          resolve(JSON.parse(xhr.responseText) as Upload[]);
          return;
        }
        try {
          const body = JSON.parse(xhr.responseText);
          reject(new Error(body.detail || '上传失败'));
        } catch {
          reject(new Error(xhr.statusText || '上传失败'));
        }
      };

      xhr.onerror = () => reject(new Error('上传失败，请检查网络或后端服务'));
      xhr.onabort = () => reject(new DOMException('上传已取消', 'AbortError'));
      xhr.send(formData);
    });
  },
  start(projectId: number) {
    return request<Task>(`/projects/${projectId}/start`, { method: 'POST' });
  },
  process(projectId: number, payload: ProcessRequest) {
    return request<Task>(`/projects/${projectId}/process`, { method: 'POST', body: JSON.stringify(payload) });
  },
  getTask(taskId: number) {
    return request<Task>(`/tasks/${taskId}`);
  },
  listProjectTasks(projectId: number) {
    return request<Task[]>(`/projects/${projectId}/tasks`);
  },
  downloadUploadUrl(projectId: number, uploadId: number) {
    return `${API_BASE}/projects/${projectId}/uploads/${uploadId}/download`;
  },
  downloadResultUrl(projectId: number, resultId: number) {
    return `${API_BASE}/projects/${projectId}/results/${resultId}/download`;
  },
  async downloadFile(path: string, filename: string) {
    const headers = new Headers();
    const token = getToken();
    if (token) headers.set('Authorization', `Bearer ${token}`);
    const response = await fetch(path, { headers });
    if (!response.ok) throw new Error('下载失败');
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(url);
  },
  listAllTasks(projects: Project[]) {
    return Promise.all(projects.map((project) => this.listProjectTasks(project.id)));
  },
  getTaskLogs(taskId: number) {
    return request<TaskLog[]>(`/tasks/${taskId}/logs`);
  },
  cancelTask(taskId: number) {
    return request<Task>(`/tasks/${taskId}`, { method: 'DELETE' });
  },
  getProjectLogs(projectId: number) {
    return request<TaskLog[]>(`/projects/${projectId}/logs`);
  },
  getProjectStatus(projectId: number) {
    return request<ProjectStatus>(`/projects/${projectId}/status`);
  },
  getProjectOutputs(projectId: number) {
    return request<ProjectOutputs>(`/projects/${projectId}/outputs`);
  },
  listResults(projectId: number) {
    return request<Result[]>(`/projects/${projectId}/results`);
  },
};
