package ru.itmo.highload.itemsservicehw1;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

import lombok.SneakyThrows;
import org.junit.jupiter.api.Test;
import org.springframework.boot.micrometer.metrics.test.autoconfigure.AutoConfigureMetrics;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;
import ru.itmo.highload.itemsservicehw1.item.ItemRepository;
import tools.jackson.databind.json.JsonMapper;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.doThrow;

@AutoConfigureMetrics
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {"POD_ID=test-pod", "DATACENTER=test-dc"}
)
class PrometheusEndpointTest {

    @LocalServerPort
    private int port;

    @MockitoSpyBean
    private ItemRepository repository;

    @Test
    void exportsHttpHistogramWithInstanceLabels() {
        try (var client = HttpClient.newHttpClient()) {
            assertThat(get(client, "/items/-1").statusCode()).isEqualTo(404);
            assertItemHistogram(client, 404);
        }
    }

    @Test
    void recordsServerErrorUnderTheMappedRoute() {
        doThrow(new IllegalStateException("Test repository failure")).when(repository).findById(-2L);

        try (var client = HttpClient.newHttpClient()) {
            assertThat(get(client, "/items/-2").statusCode()).isEqualTo(500);
            assertItemHistogram(client, 500);
        }
    }

    @Test
    void listsOnlyBusinessHandlersInPathAndMethodOrder() {
        try (var client = HttpClient.newHttpClient()) {
            var response = get(client, "/handlers");
            var mapper = new JsonMapper();

            assertThat(response.statusCode()).isEqualTo(200);
            assertThat(mapper.readTree(response.body())).isEqualTo(mapper.readTree("""
                    [
                      {"method":"POST","path":"/items"},
                      {"method":"GET","path":"/items/{id}"},
                      {"method":"PUT","path":"/items/{id}"}
                    ]
                    """));
        }
    }

    @Test
    void excludesOperationalAndUnmatchedRequestsFromHttpMetrics() {
        try (var client = HttpClient.newHttpClient()) {
            assertThat(get(client, "/health").statusCode()).isEqualTo(200);
            assertThat(get(client, "/handlers").statusCode()).isEqualTo(200);
            assertThat(get(client, "/no-business-handler").statusCode()).isEqualTo(404);
            assertThat(get(client, "/metrics").statusCode()).isEqualTo(200);

            var scrape = get(client, "/metrics");

            assertThat(scrape.statusCode()).isEqualTo(200);
            assertThat(scrape.body().lines().filter(line -> line.startsWith("http_server_requests_seconds_")))
                    .noneSatisfy(line -> assertThat(line).containsAnyOf("uri=\"/health\"", "uri=\"/handlers\"",
                            "uri=\"/metrics\"", "uri=\"/error\"", "uri=\"/**\"", "uri=\"UNKNOWN\"",
                            "uri=\"NOT_FOUND\"", "uri=\"REDIRECTION\""));
        }
    }

    private void assertItemHistogram(HttpClient client, int status) {
        var scrape = get(client, "/metrics");

        assertThat(scrape.statusCode()).isEqualTo(200);
        assertThat(scrape.body().lines())
                .anySatisfy(line -> assertThat(line)
                        .startsWith("http_server_requests_seconds_bucket{")
                        .contains("pod_id=\"test-pod\"", "datacenter=\"test-dc\"", "method=\"GET\"",
                                "uri=\"/items/{id}\"", "status=\"" + status + "\"", "le=\"+Inf\""));
    }

    @SneakyThrows
    private HttpResponse<String> get(HttpClient client, String path) {
        var request = HttpRequest.newBuilder(URI.create("http://localhost:" + port + path))
                .timeout(Duration.ofSeconds(5))
                .build();

        return client.send(request, HttpResponse.BodyHandlers.ofString());
    }

}
