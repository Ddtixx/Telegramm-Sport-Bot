# Minikube Practice 
Демонстрационное статическое веб-приложение на nginx, развёрнутое в локальном
кластере Kubernetes (Minikube). Показывает полный цикл: сборка Docker-образа →
публикация в Docker Hub → деплой через `kubectl apply` → доступ через Service →
health-check'.

## Что делает приложение

Статический лендинг проекта с двумя страницами и health-эндпоинтом:

- `/` — главная страница (лендинг).
- `/about.html` — информация о стеке и том, что демонстрируется.
- `/healthz` — health-эндпоинт, возвращает `200 OK` (используется в probes).

Nginx отдаёт статику из `/usr/share/nginx/html`, конфиг — из `nginx.conf`
(в образе) или ConfigMap (в кластере).

## Стек

- nginx 1.27-alpine
- Docker (сборка образа)
- Kubernetes / Minikube
- ConfigMap, Deployment, Service (NodePort)
- readinessProbe / livenessProbe

## Сборка образа
```bash
docker build -t ddtixx/tgbot-web:v1 .
docker push ddtixx/tgbot-web:v1```

Образ публичный - опубликован на DockerHub: ddtixx/tgbot-web:v1

## Деплой в minikube-кластер

Для начала необходимо проверить готовность кластера к работе 
```bash
minikube status```

После необходимо создать объект из файла манифеста
```bash
kubectl apply -f configmap.yml deployment.yml service.yml```

Проверка доступности подов с labels
```bash 
kubectl get pods --shiw-labels```

## URL
Поскольку в данной демонстрации используется minikube тип service был выбран NodePort
Для получения URL по которому можно открыть страницу необходимо ввести команду 
```bash 
minikube service appweb --url```
