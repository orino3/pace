# Build image

docker build -t internal-accessibe-lawsuit-intel-scrapper .

docker run --env-file .env internal-accessibe-lawsuit-intel-scrapper
